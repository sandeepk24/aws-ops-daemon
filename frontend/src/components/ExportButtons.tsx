import { exportDashboardView } from "../api/client";
import { useFilters } from "../state/FiltersContext";

export function ExportButtons({ view }: { view: string }): JSX.Element {
  const { filters } = useFilters();

  async function download(format: "csv" | "json" | "markdown"): Promise<void> {
    const exported = await exportDashboardView(view, filters, format);
    const blob = new Blob([exported.body], { type: exported.contentType });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = exported.filename;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="export-buttons">
      <button type="button" onClick={() => void download("csv")}>
        Export CSV
      </button>
      <button type="button" onClick={() => void download("json")}>
        Export JSON
      </button>
      <button type="button" onClick={() => void download("markdown")}>
        Export Markdown
      </button>
    </div>
  );
}
