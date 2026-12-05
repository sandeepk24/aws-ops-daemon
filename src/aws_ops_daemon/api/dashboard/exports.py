"""CSV, JSON, and Markdown exporters for dashboard tables."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from aws_ops_daemon.api.dashboard.schemas import DashboardEnvelope, DataProvenance, ExportResponse


def _flatten_rows(envelope: DashboardEnvelope) -> tuple[list[str], list[dict[str, Any]]]:
    if envelope.table is None:
        return [], []
    columns = [col.key for col in envelope.table.columns]
    return columns, list(envelope.table.rows)


def to_csv(envelope: DashboardEnvelope) -> str:
    columns, rows = _flatten_rows(envelope)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns or ["note"], extrasaction="ignore")
    writer.writeheader()
    if not rows:
        writer.writerow({"note": "no rows"} if "note" in (columns or ["note"]) else {})
    else:
        for row in rows:
            writer.writerow({key: row.get(key) for key in columns})
    # Provenance footer as comment-like trailing lines
    buffer.write(f"# provenance={envelope.provenance.mode}\n")
    if envelope.provenance.demo_label:
        buffer.write(f"# {envelope.provenance.demo_label}\n")
    return buffer.getvalue()


def to_json(envelope: DashboardEnvelope) -> str:
    return json.dumps(envelope.model_dump(mode="json"), indent=2, sort_keys=True)


def to_markdown(envelope: DashboardEnvelope) -> str:
    lines = [
        f"# {envelope.title}",
        "",
        f"- View: `{envelope.view}`",
        f"- Provenance: **{envelope.provenance.mode}**",
    ]
    if envelope.provenance.demo_label:
        lines.append(f"- Demo label: {envelope.provenance.demo_label}")
    if envelope.missing:
        lines.append(f"- Data state: `{envelope.missing.state}` — {envelope.missing.message}")
    lines.append("")
    if envelope.kpis:
        lines.append("## KPIs")
        for kpi in envelope.kpis:
            amount = "MISSING" if kpi.amount_usd is None else f"${kpi.amount_usd:.2f}"
            lines.append(f"- [{kpi.basis}] {kpi.label}: {amount}")
        lines.append("")
    columns, rows = _flatten_rows(envelope)
    if columns:
        lines.append("## Table")
        lines.append("| " + " | ".join(columns) + " |")
        lines.append("| " + " | ".join("---" for _ in columns) + " |")
        for row in rows:
            cells = [str(row.get(col, "")) for col in columns]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    lines.append("_Projected savings are never guaranteed. Remediations are never auto-applied._")
    return "\n".join(lines) + "\n"


def export_envelope(
    envelope: DashboardEnvelope,
    fmt: str,
) -> ExportResponse:
    normalized = fmt.lower().strip()
    if normalized == "csv":
        body = to_csv(envelope)
        content_type = "text/csv; charset=utf-8"
        ext = "csv"
    elif normalized == "markdown":
        body = to_markdown(envelope)
        content_type = "text/markdown; charset=utf-8"
        ext = "md"
    elif normalized == "json":
        body = to_json(envelope)
        content_type = "application/json; charset=utf-8"
        ext = "json"
    else:
        raise ValueError("format must be csv, json, or markdown")
    return ExportResponse(
        view=envelope.view,
        format=normalized if normalized != "markdown" else "markdown",  # type: ignore[arg-type]
        content_type=content_type,
        filename=f"{envelope.view}.{ext}",
        body=body,
        provenance=envelope.provenance,
    )


def provenance_live(notes: list[str] | None = None) -> DataProvenance:
    return DataProvenance(mode="live", demo_label=None, notes=list(notes or []))
