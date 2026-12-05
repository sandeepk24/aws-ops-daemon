"""AgentOps recommendations: deterministic workflows, bounds, tools, parallelism, compression."""

from __future__ import annotations

from collections import Counter

from aws_ops_daemon.agentops.models import (
    AgentFinding,
    AgentOpsRecommendation,
    ExecutionCostMetrics,
    FindingCategory,
)


def generate_agentops_recommendations(
    findings: list[AgentFinding],
    costs: list[ExecutionCostMetrics],
) -> list[AgentOpsRecommendation]:
    counts = Counter(finding.category for finding in findings)
    recs: list[AgentOpsRecommendation] = []

    if counts[FindingCategory.EXCESSIVE_MODEL_INVOCATIONS] or counts[FindingCategory.UNNECESSARY_PLANNER]:
        recs.append(
            AgentOpsRecommendation(
                recommendation_id="agentops-deterministic-workflows",
                category="deterministic_workflows",
                title="Replace avoidable LLM planner/model steps with deterministic workflows",
                summary=(
                    "Traces show excessive model/planner invocations. Prefer typed routers, "
                    "rule engines, or fixed DAGs for known control flow."
                ),
                severity="high",
                quality_risks=[
                    "Over-determinism can reduce flexibility on novel tasks.",
                ],
                migration_requirements=[
                    "Catalog planner decisions that are stable across sessions.",
                    "Implement deterministic branches with explicit fallbacks to LLM only when needed.",
                ],
                validation_steps=[
                    "Compare model-invocation count and task success rate before/after.",
                    "Confirm incomplete traces are not mistaken for missing planner work.",
                ],
                evidence={"finding_counts": dict(counts)},
            )
        )

    if counts[FindingCategory.EXECUTION_LOOP] or counts[FindingCategory.RETRY_AMPLIFICATION]:
        recs.append(
            AgentOpsRecommendation(
                recommendation_id="agentops-bounded-iterations",
                category="bounded_iterations",
                title="Bound agent iterations and retries",
                summary=(
                    "Loop/retry amplification was detected. Enforce max iterations, circuit breakers, "
                    "and budgeted retries per session."
                ),
                severity="high",
                quality_risks=["Hard caps may abort recoverable long tasks."],
                migration_requirements=[
                    "Set max_iterations / max_retries in the agent runtime.",
                    "Surface budget exhaustion as an explicit incomplete outcome.",
                ],
                validation_steps=[
                    "Monitor loop findings and tokens_per_iteration after rollout.",
                    "Ensure failed-with-token-cost findings decline.",
                ],
                evidence={
                    "loops": counts[FindingCategory.EXECUTION_LOOP],
                    "retries": counts[FindingCategory.RETRY_AMPLIFICATION],
                },
            )
        )

    if counts[FindingCategory.REPEATED_TOOL_CALLS] or counts[FindingCategory.LARGE_TOOL_RESULT]:
        recs.append(
            AgentOpsRecommendation(
                recommendation_id="agentops-selective-tools",
                category="selective_tool_registration",
                title="Register tools selectively and compress tool results",
                summary=(
                    "Repeated identical tool calls and/or large tool payloads increase cost and latency. "
                    "Expose fewer tools per step and compress/summarize results before re-prompting."
                ),
                severity="medium",
                quality_risks=["Over-filtering tools can block required actions."],
                migration_requirements=[
                    "Scope tool registries per agent role/stage.",
                    "Add result size budgets and caching for idempotent tools.",
                ],
                validation_steps=[
                    "Track repeated_tool_calls and large_tool_result findings.",
                    "Measure critical-path latency after compression.",
                ],
                evidence={
                    "repeated_tools": counts[FindingCategory.REPEATED_TOOL_CALLS],
                    "large_results": counts[FindingCategory.LARGE_TOOL_RESULT],
                },
            )
        )

    if counts[FindingCategory.SEQUENTIAL_INDEPENDENT]:
        recs.append(
            AgentOpsRecommendation(
                recommendation_id="agentops-safe-parallelism",
                category="safe_parallel_execution",
                title="Parallelize independent tool operations safely",
                summary=(
                    "Independent sibling tool spans ran sequentially. Fan out only when tools are "
                    "idempotent and side-effect isolated."
                ),
                severity="medium",
                quality_risks=[
                    "Unsafe parallelism can race on shared state or exceed rate limits.",
                ],
                migration_requirements=[
                    "Annotate tools as parallel-safe.",
                    "Add concurrency limits and cancellation on parent failure.",
                ],
                validation_steps=[
                    "Compare critical_path_latency_ms before/after.",
                    "Verify no new failure amplification from concurrent tools.",
                ],
                evidence={"sequential_independent": counts[FindingCategory.SEQUENTIAL_INDEPENDENT]},
            )
        )

    if counts[FindingCategory.MULTI_AGENT_OVERHEAD] or counts[FindingCategory.UNNECESSARY_SUPERVISOR]:
        recs.append(
            AgentOpsRecommendation(
                recommendation_id="agentops-state-compression",
                category="state_compression",
                title="Compress multi-agent state and reduce handoff chatter",
                summary=(
                    "Multi-agent/supervisor overhead suggests carrying less raw history across hops. "
                    "Pass compressed state summaries instead of full transcripts."
                ),
                severity="medium",
                quality_risks=["Lossy compression can drop decision-critical details."],
                migration_requirements=[
                    "Define handoff schemas with bounded fields.",
                    "Keep raw transcripts out of inter-agent messages by default.",
                ],
                validation_steps=[
                    "Measure communication span counts and tokens_per_iteration.",
                    "Confirm task success rate remains stable.",
                ],
                evidence={
                    "multi_agent": counts[FindingCategory.MULTI_AGENT_OVERHEAD],
                    "supervisor": counts[FindingCategory.UNNECESSARY_SUPERVISOR],
                },
            )
        )

    expensive = [c for c in costs if (c.total_estimated_usd or 0) > 0 and c.successful_task is False]
    if expensive or counts[FindingCategory.FAILED_WITH_TOKEN_COST]:
        recs.append(
            AgentOpsRecommendation(
                recommendation_id="agentops-fail-fast-budgets",
                category="bounded_iterations",
                title="Fail fast on doomed trajectories to stop token spend",
                summary=(
                    "Failed executions still consumed tokens. Add early-exit validators and "
                    "token budgets per attempt."
                ),
                severity="high",
                quality_risks=["Early exit may hide rare recoverable paths."],
                migration_requirements=[
                    "Track cumulative tokens per session and abort at budget.",
                    "Separate estimated AgentOps costs from FinOps actuals.",
                ],
                validation_steps=[
                    "Monitor cost_per_successful_task_usd and failed_with_token_cost findings.",
                ],
                evidence={"failed_cost_rows": len(expensive)},
            )
        )

    if not recs:
        recs.append(
            AgentOpsRecommendation(
                recommendation_id="agentops-baseline",
                category="observation",
                title="No high-severity AgentOps patterns detected",
                summary="Observed traces did not exceed configured anti-pattern thresholds.",
                severity="low",
                quality_risks=[],
                migration_requirements=[],
                validation_steps=["Continue sampling incomplete-trace rates for coverage quality."],
                evidence={"finding_counts": dict(counts)},
            )
        )
    return recs
