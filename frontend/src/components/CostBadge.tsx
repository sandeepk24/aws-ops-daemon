import type { CostBasis } from "../types/api";

const LABELS: Record<CostBasis, string> = {
  actual: "ACTUAL",
  estimated: "ESTIMATED",
  allocated: "ALLOCATED",
  unattributed: "UNATTRIBUTED",
  projected: "PROJECTED (not guaranteed)",
  missing: "MISSING",
};

export function CostBadge({ basis }: { basis: CostBasis }): JSX.Element {
  return <span className={`cost-badge basis-${basis}`}>{LABELS[basis]}</span>;
}

export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "MISSING";
  return `$${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
}
