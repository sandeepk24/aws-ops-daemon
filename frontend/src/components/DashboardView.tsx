import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { fetchDashboardView } from "../api/client";
import { useAuth } from "../state/AuthContext";
import { useFilters } from "../state/FiltersContext";
import type { DashboardEnvelope, DashboardViewKey } from "../types/api";
import { CostBadge, formatUsd } from "./CostBadge";
import { ExportButtons } from "./ExportButtons";
import { SortableTable } from "./SortableTable";
import { TrendChart } from "./TrendChart";
import { WaterfallChart } from "./WaterfallChart";

interface DashboardViewProps {
  view: DashboardViewKey;
  title: string;
  description: string;
  exportView?: string;
  requirePromptAccess?: boolean;
  enableDrilldown?: boolean;
  showRemediationDetails?: boolean;
}

export function DashboardView({
  view,
  title,
  description,
  exportView,
  requirePromptAccess = false,
  enableDrilldown = false,
  showRemediationDetails = false,
}: DashboardViewProps): JSX.Element {
  const { filters, setFilters } = useFilters();
  const { me } = useAuth();
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardEnvelope | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedFinding, setSelectedFinding] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    if (requirePromptAccess && me && !me.prompt_analytics_allowed) {
      setError("Prompt analytics requires prompt_reader or admin role.");
      setLoading(false);
      setData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    void fetchDashboardView(view, filters)
      .then((envelope) => {
        if (!cancelled) {
          setData(envelope);
          setError(null);
          setSelectedFinding(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setData(null);
          setError(err instanceof Error ? err.message : "failed to load view");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [view, filters, me, requirePromptAccess]);

  return (
    <section className="dashboard-view">
      <div className="view-header">
        <div>
          <h2>{title}</h2>
          <p>{description}</p>
        </div>
        {exportView ? <ExportButtons view={exportView} /> : null}
      </div>

      {loading ? <p className="muted">Loading from API…</p> : null}

      {error ? (
        <div className="error-banner">
          <strong>Could not load this view.</strong>
          <div>{error}</div>
          <p className="muted" style={{ margin: "0.5rem 0 0" }}>
            Start the API (`aws-ops-daemon serve` or `ai-lens serve`) and keep Vite proxied to
            port 8080. If you have no live snapshots yet, enable synthetic demo mode.
          </p>
          <div className="error-actions">
            {!filters.demo ? (
              <button type="button" onClick={() => setFilters({ demo: true })}>
                Enable synthetic demo mode
              </button>
            ) : null}
            <button type="button" onClick={() => window.location.reload()}>
              Retry
            </button>
          </div>
        </div>
      ) : null}

      {!loading && !error && !data ? (
        <div className="empty-card">
          No payload returned for this view. Try enabling synthetic demo mode or collecting live
          snapshots.
        </div>
      ) : null}

      {data ? (
        <>
          {data.provenance.mode === "synthetic_demo" ? (
            <div className="demo-banner">
              {data.provenance.demo_label ?? "SYNTHETIC DEMO DATA — not from your AWS account"}
            </div>
          ) : (
            <div className="live-banner">LIVE snapshot data</div>
          )}

          {data.missing ? (
            <div className={`state-banner state-${data.missing.state.toLowerCase()}`}>
              <strong>{data.missing.state}</strong> — {data.missing.message}
              {data.missing.state === "MISSING" && !filters.demo ? (
                <div className="error-actions">
                  <button type="button" onClick={() => setFilters({ demo: true })}>
                    Show labeled demo data
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}

          <div className="kpi-grid">
            {data.kpis.map((kpi, idx) => (
              <div key={`${kpi.label}-${idx}`} className="kpi-card">
                <div className="kpi-label">{kpi.label}</div>
                <div className="kpi-value">{formatUsd(kpi.amount_usd)}</div>
                <CostBadge basis={kpi.basis} />
              </div>
            ))}
          </div>

          {data.details && Object.keys(data.details).length > 0 && view === "overview" ? (
            <div className="panel">
              <h3>Bedrock priority signals</h3>
              <ul className="detail-list">
                {data.details.top_model ? (
                  <li>
                    Top model: <code>{String(data.details.top_model)}</code>
                  </li>
                ) : null}
                {data.details.top_application ? (
                  <li>
                    Top application: <code>{String(data.details.top_application)}</code>
                  </li>
                ) : null}
                {data.details.top_prompt_template ? (
                  <li>
                    Top prompt template: <code>{String(data.details.top_prompt_template)}</code>
                  </li>
                ) : null}
                {data.details.avg_input_tokens != null ? (
                  <li>Avg input tokens: {String(data.details.avg_input_tokens)}</li>
                ) : null}
                {data.details.avg_output_tokens != null ? (
                  <li>Avg output tokens: {String(data.details.avg_output_tokens)}</li>
                ) : null}
                {data.details.avg_retrieved_context_tokens != null ? (
                  <li>
                    Avg retrieved context tokens: {String(data.details.avg_retrieved_context_tokens)}
                  </li>
                ) : null}
              </ul>
              <p className="muted">
                Quick links: <Link to="/models">models</Link> ·{" "}
                <Link to="/applications">applications</Link> · <Link to="/users">users</Link> ·{" "}
                <Link to="/prompts">prompts</Link> · <Link to="/rag">RAG</Link> ·{" "}
                <Link to="/anomalies">anomalies</Link> ·{" "}
                <Link to="/recommendations">remediations</Link> ·{" "}
                <Link to="/optimization-tracking">optimization tracking</Link>
              </p>
            </div>
          ) : null}

          {data.trends.length > 0 ? (
            <div className="panel">
              <h3>Daily / monthly spending trends</h3>
              <TrendChart points={data.trends} />
            </div>
          ) : null}

          {data.comparisons.length > 0 ? (
            <div className="panel">
              <h3>Cost comparisons</h3>
              <ul>
                {data.comparisons.map((row, idx) => (
                  <li key={idx}>
                    {String(row.label ?? "comparison")}: actual{" "}
                    {formatUsd(numberOrNull(row.actual_usd))} vs estimated{" "}
                    {formatUsd(numberOrNull(row.estimated_usd))}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {data.waterfalls.map((segments, idx) => (
            <div className="panel" key={idx}>
              <h3>Latency waterfall {data.waterfalls.length > 1 ? `#${idx + 1}` : ""}</h3>
              <WaterfallChart segments={segments} />
            </div>
          ))}

          {data.graph ? (
            <div className="panel">
              <h3>Dependency graph</h3>
              <p className="muted">
                {(data.graph.nodes ?? []).length} nodes · {(data.graph.edges ?? []).length} edges
                (confirmed vs inferred confidence preserved from inventory)
              </p>
              <div className="graph-list">
                {(data.graph.edges ?? []).slice(0, 40).map((edge, idx) => (
                  <div key={idx} className="graph-edge">
                    {String(edge.source)} → {String(edge.target)}{" "}
                    <span className="muted">[{String(edge.confidence ?? "unknown")}]</span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {data.table ? (
            <div className="panel">
              <h3>Details</h3>
              <SortableTable
                table={data.table}
                onRowClick={
                  enableDrilldown || showRemediationDetails
                    ? (row) => {
                        if (showRemediationDetails) {
                          setSelectedFinding(row);
                          return;
                        }
                        const next =
                          typeof row.next_level === "string"
                            ? row.next_level
                            : typeof row.drilldown_model === "string"
                              ? "model"
                              : null;
                        if (next) {
                          navigate(
                            `/drilldown?level=${encodeURIComponent(next)}&parent_id=${encodeURIComponent(String(row.id ?? row.label ?? row.anomaly_id ?? ""))}`,
                          );
                        }
                      }
                    : undefined
                }
              />
              {enableDrilldown ? (
                <p className="muted">
                  Click a row to drill down when telemetry permits. Or open{" "}
                  <Link to="/drilldown?level=month">monthly drill-down</Link>
                  {view === "anomalies" ? (
                    <>
                      {" "}
                      · anomaly grains:{" "}
                      <Link to="/drilldown?level=model">model</Link> ·{" "}
                      <Link to="/drilldown?level=application">application</Link> ·{" "}
                      <Link to="/drilldown?level=user">user</Link> ·{" "}
                      <Link to="/drilldown?level=invocation">invocation</Link>
                    </>
                  ) : null}
                  .
                </p>
              ) : null}
              {showRemediationDetails ? (
                <p className="muted">
                  Click a finding for developer-ready remediation details. Track realized savings in{" "}
                  <Link to="/optimization-tracking">Optimization Tracking</Link>.
                </p>
              ) : null}
            </div>
          ) : null}

          {selectedFinding && showRemediationDetails ? (
            <div className="panel remediation-panel">
              <h3>{String(selectedFinding.title ?? "Remediation")}</h3>
              <dl className="remediation-grid">
                <dt>Application</dt>
                <dd>{String(selectedFinding.affected_application ?? "unknown")}</dd>
                <dt>Model</dt>
                <dd>{String(selectedFinding.affected_model ?? "unknown")}</dd>
                <dt>Root cause</dt>
                <dd>{String(selectedFinding.root_cause_hypothesis ?? "—")}</dd>
                <dt>Current spend</dt>
                <dd>{formatUsd(numberOrNull(selectedFinding.current_estimated_cost_usd))}</dd>
                <dt>Savings range</dt>
                <dd>
                  {formatUsd(numberOrNull(selectedFinding.projected_savings_low))} –{" "}
                  {formatUsd(numberOrNull(selectedFinding.projected_savings_high))} (not guaranteed)
                </dd>
                <dt>Confidence</dt>
                <dd>{String(selectedFinding.confidence ?? "—")}</dd>
                <dt>Latency impact</dt>
                <dd>{String(selectedFinding.latency_impact ?? "—")}</dd>
                <dt>Evidence</dt>
                <dd>
                  <pre>{JSON.stringify(selectedFinding.observed_evidence ?? {}, null, 2)}</pre>
                </dd>
                <dt>Code / config changes</dt>
                <dd>
                  <ul>
                    {asStringList(selectedFinding.code_or_config_changes).map((step) => (
                      <li key={step}>{step}</li>
                    ))}
                  </ul>
                </dd>
                <dt>Validation</dt>
                <dd>
                  <ul>
                    {asStringList(selectedFinding.validation_plan).map((step) => (
                      <li key={step}>{step}</li>
                    ))}
                  </ul>
                </dd>
                <dt>Risks</dt>
                <dd>
                  <ul>
                    {asStringList(selectedFinding.quality_risks).map((r) => (
                      <li key={`q-${r}`}>Quality: {r}</li>
                    ))}
                    {asStringList(selectedFinding.security_risks).map((r) => (
                      <li key={`s-${r}`}>Security: {r}</li>
                    ))}
                    {selectedFinding.operational_risk ? (
                      <li>Operational: {String(selectedFinding.operational_risk)}</li>
                    ) : null}
                  </ul>
                </dd>
              </dl>
            </div>
          ) : null}

          {data.notes.length > 0 ? (
            <ul className="notes">
              {data.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

function numberOrNull(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}
