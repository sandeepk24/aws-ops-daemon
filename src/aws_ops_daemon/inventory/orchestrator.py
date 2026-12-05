"""Multi-account inventory discovery orchestration."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from datetime import UTC, datetime

from aws_ops_daemon.aws.guards import ensure_read_only
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.inventory.api_catalog import validate_inventory_api_catalog
from aws_ops_daemon.inventory.clients import RefreshableTargetSession
from aws_ops_daemon.inventory.concurrency import run_bounded
from aws_ops_daemon.inventory.discoverers import discover_region_inventory
from aws_ops_daemon.inventory.graph import DependencyGraphBuilder
from aws_ops_daemon.inventory.models import InventoryError, InventorySnapshot, TargetDiscoveryResult
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.inventory")


class InventoryDiscoveryService:
    """Discover AI-related AWS resources across configured accounts and regions."""

    def __init__(
        self,
        config: AppConfig,
        session_factory: AwsSessionFactory | None = None,
        repository: InventoryRepository | None = None,
        graph_builder: DependencyGraphBuilder | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory or AwsSessionFactory()
        self._repository = repository or InventoryRepository(config.storage.sqlite_path)
        self._graph_builder = graph_builder or DependencyGraphBuilder()

    def discover(self, *, persist: bool = True) -> InventorySnapshot:
        """Run read-only inventory discovery and optionally persist a snapshot."""
        ensure_read_only(self._config)
        validate_inventory_api_catalog()
        self._repository.initialize()

        targets = [
            SessionTarget(account=account, region=region)
            for account in self._config.aws.accounts
            if account.enabled
            for region in account.regions
        ]
        LOGGER.info(
            "starting inventory discovery",
            extra={"targets": len(targets), "read_only": self._config.app.read_only},
        )

        # Bound concurrency across account/region pairs using the stricter of the two caps.
        max_workers = max(
            1,
            min(
                self._config.aws.collection.max_parallel_accounts
                * self._config.aws.collection.max_parallel_regions,
                len(targets) or 1,
            ),
        )
        target_results = run_bounded(
            targets,
            self._discover_target,
            max_workers=max_workers,
        )

        resources = [resource for result in target_results for resource in result.resources]
        enriched_resources, edges = self._graph_builder.build(resources)
        errors = [error for result in target_results for error in result.errors]
        state = _snapshot_state(target_results, resources, errors)
        summary = dict(Counter(resource.kind.value for resource in enriched_resources))
        summary["edges_confirmed"] = sum(
            1 for edge in edges if edge.confidence.value == "confirmed"
        )
        summary["edges_inferred"] = sum(
            1 for edge in edges if edge.confidence.value == "inferred"
        )
        summary["targets"] = len(target_results)
        summary["errors"] = len(errors)

        snapshot = InventorySnapshot(
            snapshot_id=str(uuid.uuid4()),
            created_at=datetime.now(UTC),
            state=state,
            read_only=True,
            targets=target_results,
            resources=enriched_resources,
            edges=edges,
            errors=errors,
            summary=summary,
        )
        if persist:
            self._repository.save_snapshot(snapshot)
            LOGGER.info(
                "persisted inventory snapshot",
                extra={"snapshot_id": snapshot.snapshot_id, "state": snapshot.state.value},
            )
        return snapshot

    def _discover_target(self, target: SessionTarget) -> TargetDiscoveryResult:
        holder = RefreshableTargetSession(target, self._session_factory)
        try:
            return discover_region_inventory(holder)
        except Exception as exc:
            now = datetime.now(UTC)
            return TargetDiscoveryResult(
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                state=MissingDataState.ERROR,
                resources=[],
                errors=[
                    InventoryError(
                        scope="target",
                        error_type=type(exc).__name__,
                        message=str(exc),
                        retryable=False,
                    )
                ],
                started_at=now,
                finished_at=now,
            )


def _snapshot_state(
    targets: list[TargetDiscoveryResult],
    resources: list,
    errors: list[InventoryError],
) -> MissingDataState:
    if resources and not errors and all(target.state == MissingDataState.AVAILABLE for target in targets):
        return MissingDataState.AVAILABLE
    if resources and errors:
        return MissingDataState.PARTIAL
    if resources:
        return MissingDataState.PARTIAL
    if errors:
        return MissingDataState.ERROR
    return MissingDataState.MISSING
