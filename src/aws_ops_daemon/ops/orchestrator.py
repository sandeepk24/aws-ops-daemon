"""Coordinated collect/analyze with locking, checkpoints, budgets, and recovery."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable

from aws_ops_daemon.agentops.service import AgentOpsService
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.finops.service import BedrockFinOpsService
from aws_ops_daemon.inventory.orchestrator import InventoryDiscoveryService
from aws_ops_daemon.latency.service import LatencyAnalysisService
from aws_ops_daemon.ops.budgets import RunBudgetTracker
from aws_ops_daemon.ops.checkpoints import CheckpointStore
from aws_ops_daemon.ops.lock import SingleWriterLock
from aws_ops_daemon.ops.publisher import AtomicPublisher
from aws_ops_daemon.ops.sanitize import sanitize_text
from aws_ops_daemon.ops.schedule import ALL_LENSES, due_lenses, frequency_hours
from aws_ops_daemon.prompts.service import PromptAnalyticsService
from aws_ops_daemon.rag.service import RagAnalyticsService
from aws_ops_daemon.storage_opt.service import StorageOptimizationService


@dataclass
class LensRunResult:
    lens: str
    status: str
    detail: str = ""
    skipped: bool = False
    targets: list[str] = field(default_factory=list)


@dataclass
class OrchestratorResult:
    started_at: str
    finished_at: str
    results: list[LensRunResult] = field(default_factory=list)
    budget: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class OpsOrchestrator:
    def __init__(self, container: ApplicationContainer) -> None:
        self.container = container
        self.config: AppConfig = container.config
        self.checkpoints = CheckpointStore(self.config.ops.checkpoint_dir)
        self.publisher = AtomicPublisher(
            self.config.ops.staging_dir, self.config.ops.published_dir
        )

    def _targets(self) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for account in self.config.aws.accounts:
            if not account.enabled:
                continue
            for region in account.regions:
                pairs.append((account.account_id, region))
        return pairs

    def _lens_is_due(self, lens: str, *, force: bool) -> bool:
        if force:
            return True
        # Due if any account/region is due (partial coverage recovery).
        hours = frequency_hours(self.config.ops.frequencies, lens)
        for account_id, region in self._targets():
            due = due_lenses(
                self.config,
                self.checkpoints,
                account_id=account_id,
                region=region,
                lenses=[lens],
            )
            if due:
                return True
        _ = hours
        return False

    def collect(
        self,
        *,
        lenses: list[str] | None = None,
        force: bool = False,
        dry_run: bool = False,
    ) -> OrchestratorResult:
        started = datetime.now(UTC)
        budget = RunBudgetTracker.from_config(self.config)
        results: list[LensRunResult] = []
        notes: list[str] = [
            "Using host IAM credential chain / STS AssumeRole only.",
            "Static AWS credentials must not be embedded in containers or config.",
            f"Bounded concurrency accounts={self.config.aws.collection.max_parallel_accounts} "
            f"regions={self.config.aws.collection.max_parallel_regions}.",
        ]

        selected = lenses or list(ALL_LENSES)
        with SingleWriterLock(
            self.config.ops.lock_path,
            timeout_seconds=self.config.ops.lock_timeout_seconds,
            stale_seconds=self.config.ops.lock_stale_seconds,
            purpose="ai-lens-collect",
        ):
            runnable = [lens for lens in selected if self._lens_is_due(lens, force=force)]
            for lens in selected:
                if lens not in runnable:
                    results.append(
                        LensRunResult(
                            lens=lens,
                            status="skipped",
                            detail="not due per configured frequency",
                            skipped=True,
                        )
                    )

            # Lenses run sequentially under the single-writer lock to protect SQLite.
            # Account/region concurrency remains bounded inside each lens service.
            for lens in runnable:
                targets = [f"{a}/{r}" for a, r in self._targets()]
                for account_id, region in self._targets():
                    self.checkpoints.mark_attempt(lens, account_id, region)
                if dry_run:
                    for account_id, region in self._targets():
                        self.checkpoints.mark_success(
                            lens,
                            account_id,
                            region,
                            window_end=datetime.now(UTC),
                            note="dry-run",
                        )
                    results.append(
                        LensRunResult(
                            lens=lens,
                            status="dry_run",
                            detail="no AWS calls",
                            targets=targets,
                        )
                    )
                    continue
                try:
                    if lens == "bedrock_finops":
                        budget.consume_cost_explorer(1)
                        if self.config.finops.cur_athena.enabled:
                            budget.consume_athena(1)
                    if lens in {"latency_analysis", "rag_optimization", "agentops"}:
                        budget.consume_cloudwatch(1)
                    self._execute_lens(lens)
                    for account_id, region in self._targets():
                        self.checkpoints.mark_success(
                            lens,
                            account_id,
                            region,
                            window_end=datetime.now(UTC),
                        )
                    results.append(
                        LensRunResult(lens=lens, status="success", targets=targets)
                    )
                except Exception as exc:  # noqa: BLE001
                    detail = sanitize_text(str(exc))
                    for account_id, region in self._targets():
                        self.checkpoints.mark_failure(lens, account_id, region, detail)
                    results.append(
                        LensRunResult(
                            lens=lens,
                            status="failed",
                            detail=detail,
                            targets=targets,
                        )
                    )
                    if not self.config.ops.fail_open_on_partial:
                        raise

            finished = datetime.now(UTC)
            self.publisher.publish_json(
                f"runs/collect-{started.strftime('%Y%m%dT%H%M%SZ')}.json",
                {
                    "started_at": started.isoformat(),
                    "finished_at": finished.isoformat(),
                    "results": [r.__dict__ for r in results],
                    "budget": budget.summary(),
                    "notes": notes,
                },
            )

        return OrchestratorResult(
            started_at=started.isoformat(),
            finished_at=datetime.now(UTC).isoformat(),
            results=results,
            budget=budget.summary(),
            notes=notes,
        )

    def _execute_lens(self, lens: str) -> None:
        handlers: dict[str, Callable[[], Any]] = {
            "inventory": lambda: InventoryDiscoveryService(
                config=self.config, session_factory=self.container.session_factory
            ).discover(persist=True),
            "bedrock_finops": lambda: BedrockFinOpsService(
                config=self.config, session_factory=self.container.session_factory
            ).analyze(persist=True),
            "latency_analysis": lambda: LatencyAnalysisService(
                config=self.config, session_factory=self.container.session_factory
            ).analyze(persist=True),
            "prompt_analytics": lambda: PromptAnalyticsService(
                config=self.config, session_factory=self.container.session_factory
            ).analyze(persist=True),
            "rag_optimization": lambda: RagAnalyticsService(
                config=self.config, session_factory=self.container.session_factory
            ).analyze(persist=True),
            "storage_optimization": lambda: StorageOptimizationService(
                config=self.config, session_factory=self.container.session_factory
            ).analyze(persist=True),
            "agentops": lambda: AgentOpsService(
                config=self.config, session_factory=self.container.session_factory
            ).analyze(persist=True),
        }
        handler = handlers.get(lens)
        if handler is None:
            raise ValueError(f"unsupported lens: {lens}")
        handler()
