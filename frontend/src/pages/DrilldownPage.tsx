import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { fetchDashboardView } from "../api/client";
import { CostBadge, formatUsd } from "../components/CostBadge";
import { SortableTable } from "../components/SortableTable";
import { useFilters } from "../state/FiltersContext";
import type { DashboardEnvelope } from "../types/api";

export function DrilldownPage(): JSX.Element {
  const [params, setParams] = useSearchParams();
  const level = params.get("level") ?? "month";
  const parentId = params.get("parent_id") ?? "";
  const { filters, setFilters } = useFilters();
  const [data, setData] = useState<DashboardEnvelope | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const extra = useMemo(() => ({ level, parent_id: parentId }), [level, parentId]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void fetchDashboardView("drilldown", filters, extra)
      .then((envelope) => {
        if (!cancelled) {
          setData(envelope);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setData(null);
          setError(err instanceof Error ? err.message : "drill-down failed");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [filters, extra]);

  return (
    <section className="dashboard-view">
      <div className="view-header">
        <div>
          <h2>Cost Drill-down</h2>
          <p>
            Month → model → application → user → invocation (or template / agent) when telemetry
            permits. Current level: <code>{level}</code>
            {parentId ? (
              <>
                {" "}
                · parent <code>{parentId}</code>
              </>
            ) : null}
          </p>
        </div>
      </div>
      <p className="muted">
        Jump:{" "}
        {["month", "model", "application", "user", "template", "agent", "invocation"].map(
          (lvl, idx) => (
            <span key={lvl}>
              {idx > 0 ? " · " : null}
              <button
                type="button"
                className="linkish"
                onClick={() => setParams({ level: lvl, parent_id: parentId })}
              >
                {lvl}
              </button>
            </span>
          ),
        )}
      </p>
      {loading ? <p className="muted">Loading drill-down…</p> : null}
      {error ? (
        <div className="error-banner">
          <strong>Drill-down failed.</strong>
          <div>{error}</div>
          {!filters.demo ? (
            <div className="error-actions">
              <button type="button" onClick={() => setFilters({ demo: true })}>
                Enable synthetic demo mode
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
      {data?.provenance.mode === "synthetic_demo" ? (
        <div className="demo-banner">{data.provenance.demo_label}</div>
      ) : null}
      {data?.kpis.map((kpi, idx) => (
        <div key={`${kpi.label}-${idx}`} className="kpi-card">
          <div className="kpi-label">{kpi.label}</div>
          <div className="kpi-value">{formatUsd(kpi.amount_usd)}</div>
          <CostBadge basis={kpi.basis} />
        </div>
      ))}
      {data?.table ? (
        <div className="panel">
          <h3>Drill-down rows</h3>
          <SortableTable
            table={data.table}
            onRowClick={(row) => {
              const next = row.next_level;
              if (typeof next === "string" && next) {
                setParams({
                  level: next,
                  parent_id: String(row.id ?? row.label ?? ""),
                });
              }
            }}
          />
        </div>
      ) : null}
      {data?.notes.map((note) => (
        <p key={note} className="muted">
          {note}
        </p>
      ))}
    </section>
  );
}
