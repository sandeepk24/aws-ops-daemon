import type { PaginatedTable } from "../types/api";
import { useFilters } from "../state/FiltersContext";

interface SortableTableProps {
  table: PaginatedTable;
  onRowClick?: (row: Record<string, unknown>) => void;
}

export function SortableTable({ table, onRowClick }: SortableTableProps): JSX.Element {
  const { setFilters } = useFilters();

  function toggleSort(key: string, sortable: boolean): void {
    if (!sortable) return;
    const nextDir = table.sort_by === key && table.sort_dir === "desc" ? "asc" : "desc";
    setFilters({ sort_by: key, sort_dir: nextDir, page: 1 });
  }

  const totalPages = Math.max(1, Math.ceil(table.total_rows / table.page_size));

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {table.columns.map((col) => {
              const sortable = col.sortable !== false;
              return (
                <th key={col.key}>
                  <button
                    type="button"
                    className="sort-btn"
                    disabled={!sortable}
                    onClick={() => toggleSort(col.key, sortable)}
                  >
                    {col.label}
                    {table.sort_by === col.key ? (table.sort_dir === "asc" ? " ↑" : " ↓") : ""}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {table.rows.length === 0 ? (
            <tr>
              <td colSpan={table.columns.length} className="muted">
                No rows for the current filters.
              </td>
            </tr>
          ) : (
            table.rows.map((row, idx) => (
              <tr
                key={idx}
                className={onRowClick ? "clickable-row" : undefined}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
              >
                {table.columns.map((col) => (
                  <td key={col.key}>{formatCell(row[col.key])}</td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
      <div className="pagination">
        <button
          type="button"
          disabled={table.page <= 1}
          onClick={() => setFilters({ page: table.page - 1 })}
        >
          Previous
        </button>
        <span>
          Page {table.page} / {totalPages} · {table.total_rows} rows
        </span>
        <button
          type="button"
          disabled={table.page >= totalPages}
          onClick={() => setFilters({ page: table.page + 1 })}
        >
          Next
        </button>
      </div>
    </div>
  );
}

function formatCell(value: unknown): string {
  if (value === null || value === undefined) return "MISSING";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
  return String(value);
}
