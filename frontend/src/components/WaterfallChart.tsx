import type { WaterfallSegment } from "../types/api";

export function WaterfallChart({ segments }: { segments: WaterfallSegment[] }): JSX.Element {
  if (!segments.length) return <p className="muted">No waterfall spans.</p>;
  const total = Math.max(...segments.map((s) => s.start_ms + s.duration_ms), 1);
  return (
    <div className="waterfall">
      {segments.map((segment) => (
        <div key={`${segment.name}-${segment.start_ms}`} className="waterfall-row">
          <div className="waterfall-label">
            {segment.name}
            {segment.category ? <span className="muted"> · {segment.category}</span> : null}
          </div>
          <div className="waterfall-track">
            <div
              className="waterfall-bar"
              style={{
                marginLeft: `${(segment.start_ms / total) * 100}%`,
                width: `${Math.max((segment.duration_ms / total) * 100, 1)}%`,
              }}
              title={`${segment.duration_ms.toFixed(0)} ms`}
            />
          </div>
          <div className="waterfall-ms">{segment.duration_ms.toFixed(0)} ms</div>
        </div>
      ))}
    </div>
  );
}
