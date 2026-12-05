import type { TrendPoint } from "../types/api";

interface TrendChartProps {
  points: TrendPoint[];
}

export function TrendChart({ points }: TrendChartProps): JSX.Element {
  if (!points.length) {
    return <p className="muted">No trend points available.</p>;
  }
  const width = 640;
  const height = 180;
  const pad = 28;
  const values = points.flatMap((p) => [p.actual_usd ?? 0, p.estimated_usd ?? 0]);
  const max = Math.max(...values, 1);
  const step = (width - pad * 2) / Math.max(points.length - 1, 1);

  const actualPath = points
    .map((p, i) => {
      const x = pad + i * step;
      const y = height - pad - ((p.actual_usd ?? 0) / max) * (height - pad * 2);
      return `${i === 0 ? "M" : "L"}${x},${y}`;
    })
    .join(" ");
  const estimatedPath = points
    .map((p, i) => {
      const x = pad + i * step;
      const y = height - pad - ((p.estimated_usd ?? 0) / max) * (height - pad * 2);
      return `${i === 0 ? "M" : "L"}${x},${y}`;
    })
    .join(" ");

  return (
    <div className="chart-panel">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Spend trend chart">
        <path d={actualPath} className="trend-actual" fill="none" strokeWidth="2.5" />
        <path d={estimatedPath} className="trend-estimated" fill="none" strokeWidth="2.5" strokeDasharray="5 4" />
        {points.map((p, i) => (
          <text key={p.period} x={pad + i * step} y={height - 8} textAnchor="middle" className="chart-label">
            {p.period}
          </text>
        ))}
      </svg>
      <div className="chart-legend">
        <span className="legend-actual">Actual</span>
        <span className="legend-estimated">Estimated</span>
      </div>
    </div>
  );
}
