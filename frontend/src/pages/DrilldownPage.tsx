import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import { fetchDashboardView } from "../api/client";
import { CostBadge, formatUsd } from "../components/CostBadge";
import { SortableTable } from "../components/SortableTable";
import { useFilters } from "../state/FiltersContext";
import { useEffect, useState } from "react";
import type { DashboardEnvelope } from "../types/api";

export function DrilldownPage(): JSX.Element {
  const [params, setParams] = useSearchParams();
  const level = params.get("level") ?? "month";
  const parentId = params.get("parent_id") ?? "";
  const { filters } = useFilters();
  const [data, setData] = useState<DashboardEnvelope | null>(null);
  const [error, setError] = useState<string | null>(null);

  const extra = useMemo(() => ({ level, parent_id: parentId }), [level, parentId]);

  useEffect(() => {
    let cancelled = false;
    void fetchDashboardView("drilldown", filters, extra)
      .then((envelope) => {
        if (!cancelled) {
          setData(envelope);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "drill-down failed");
      });
    return () => {
      cancelled = true;
    };
  }, [filters, extra]);

  return (
    <section className="dashboard-view">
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
      {error ? <div className="error-banner">{error}</div> : null}
      {data?.provenance.mode === "synthetic_demo" ? (
        <div className="demo-banner">{data.provenance.demo_label}</div>
      ) : null}
      {data?.kpis.map((kpi) => (
        <div key={kpi.label} className="kpi-card inline">
          {kpi.label}: {formatUsd(kpi.amount_usd)} <CostBadge basis={kpi.basis} />
        </div>
      ))}
      {data?.table ? (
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
      ) : null}
      {data?.notes.map((note) => (
        <p key={note} className="muted">
          {note}
        </p>
      ))}
    </section>
  );
}
