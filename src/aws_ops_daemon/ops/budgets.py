"""Enforce Athena, CloudWatch, and Cost Explorer request budgets."""

from __future__ import annotations

from dataclasses import dataclass, field

from aws_ops_daemon.config.models import AppConfig, OpsBudgetSettings


@dataclass
class RunBudgetTracker:
    """In-process counters for a single collection/analyze run."""

    limits: OpsBudgetSettings
    athena_queries: int = 0
    cloudwatch_metric_queries: int = 0
    cost_explorer_requests: int = 0
    notes: list[str] = field(default_factory=list)

    @classmethod
    def from_config(cls, config: AppConfig) -> "RunBudgetTracker":
        ops = config.ops.budgets
        # Lens settings can tighten (not loosen) the ops ceilings.
        athena_cap = min(
            ops.athena_max_queries_per_run,
            config.finops.cur_athena.max_queries_per_run,
        )
        cw_cap = min(
            ops.cloudwatch_max_metric_queries_per_run,
            config.latency.max_metric_queries_per_run,
        )
        ce_cap = min(
            ops.cost_explorer_max_requests_per_run,
            config.finops.max_cost_explorer_requests_per_run,
        )
        return cls(
            limits=OpsBudgetSettings(
                athena_max_queries_per_run=athena_cap,
                cloudwatch_max_metric_queries_per_run=cw_cap,
                cost_explorer_max_requests_per_run=ce_cap,
            )
        )

    def consume_athena(self, count: int = 1) -> None:
        if self.athena_queries + count > self.limits.athena_max_queries_per_run:
            raise RuntimeError(
                f"Athena workgroup query budget exceeded "
                f"({self.limits.athena_max_queries_per_run} max)"
            )
        self.athena_queries += count

    def consume_cloudwatch(self, count: int = 1) -> None:
        if self.cloudwatch_metric_queries + count > self.limits.cloudwatch_max_metric_queries_per_run:
            raise RuntimeError(
                f"CloudWatch metric query budget exceeded "
                f"({self.limits.cloudwatch_max_metric_queries_per_run} max)"
            )
        self.cloudwatch_metric_queries += count

    def consume_cost_explorer(self, count: int = 1) -> None:
        if self.cost_explorer_requests + count > self.limits.cost_explorer_max_requests_per_run:
            raise RuntimeError(
                f"Cost Explorer request budget exceeded "
                f"({self.limits.cost_explorer_max_requests_per_run} max)"
            )
        self.cost_explorer_requests += count

    def summary(self) -> dict[str, int]:
        return {
            "athena_queries": self.athena_queries,
            "athena_limit": self.limits.athena_max_queries_per_run,
            "cloudwatch_metric_queries": self.cloudwatch_metric_queries,
            "cloudwatch_limit": self.limits.cloudwatch_max_metric_queries_per_run,
            "cost_explorer_requests": self.cost_explorer_requests,
            "cost_explorer_limit": self.limits.cost_explorer_max_requests_per_run,
        }
