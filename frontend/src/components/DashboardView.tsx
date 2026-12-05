import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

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
}

export function DashboardView({
  view,
  title,
  description,
  exportView,
  requirePromptAccess = false,
  enableDrilldown = false,
}: DashboardViewProps): JSX.Element {
  const { filters } = useFilters();
  const { me } = useAuth();
  const [data, setData] = useState<DashboardEnvelope | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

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
      {error ? <div className="error-banner">{error}</div> : null}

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
            </div>
          ) : null}

          <div className="kpi-grid">
            {data.kpis.map((kpi) => (
              <div key={kpi.label} className="kpi-card">
                <div className="kpi-label">{kpi.label}</div>
                <div className="kpi-value">{formatUsd(kpi.amount_usd)}</div>
                <CostBadge basis={kpi.basis} />
              </div>
            ))}
          </div>

          {data.trends.length > 0 ? (
            <div className="panel">
              <h3>Trends</h3>
              <TrendChart points={data.trends} />
            </div>
          ) : null}

          {data.comparisons.length > 0 ? (
            <div className="panel">
              <h3>Cost comparisons</h3>
              <ul>
                {data.comparisons.map((row, idx) => (
                  <li key={idx}>
                    {String(row.label ?? "comparison")}: actual {formatUsd(numberOrNull(row.actual_usd))}{" "}
                    vs estimated {formatUsd(numberOrNull(row.estimated_usd))}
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
                  enableDrilldown
                    ? (row) => {
                        const next = row.next_level;
                        if (typeof next === "string" && next) {
                          window.location.assign(
                            `/drilldown?level=${encodeURIComponent(next)}&parent_id=${encodeURIComponent(String(row.id ?? row.label ?? ""))}`,
                          );
                        }
                      }
                    : undefined
                }
              />
              {enableDrilldown ? (
                <p className="muted">
                  Click a row to drill down when telemetry permits. Or open{" "}
                  <Link to="/drilldown?level=month">monthly drill-down</Link>.
                </p>
              ) : null}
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
