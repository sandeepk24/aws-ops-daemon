import { useEffect, useState } from "react";

import { fetchFilterOptions } from "../api/client";
import { useFilters } from "../state/FiltersContext";
import type { FilterOptionsResponse } from "../types/api";

export function FilterBar(): JSX.Element {
  const { filters, setFilters, resetFilters } = useFilters();
  const [options, setOptions] = useState<FilterOptionsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void fetchFilterOptions(filters)
      .then((data) => {
        if (!cancelled) {
          setOptions(data);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "filter options failed");
      });
    return () => {
      cancelled = true;
    };
  }, [filters.demo]);

  return (
    <section className="filter-bar">
      <div className="filter-grid">
        <label>
          Account
          <select
            value={filters.account_id}
            onChange={(e) => setFilters({ account_id: e.target.value })}
          >
            <option value="">All</option>
            {(options?.accounts ?? []).map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <label>
          Region
          <select value={filters.region} onChange={(e) => setFilters({ region: e.target.value })}>
            <option value="">All</option>
            {(options?.regions ?? []).map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <label>
          Environment
          <select
            value={filters.environment}
            onChange={(e) => setFilters({ environment: e.target.value })}
          >
            <option value="">All</option>
            {(options?.environments ?? []).map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <label>
          Application
          <select
            value={filters.application}
            onChange={(e) => setFilters({ application: e.target.value })}
          >
            <option value="">All</option>
            {(options?.applications ?? []).map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <label>
          Model
          <select value={filters.model} onChange={(e) => setFilters({ model: e.target.value })}>
            <option value="">All</option>
            {(options?.models ?? []).map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <label>
          User fingerprint
          <select
            value={filters.user_fingerprint}
            onChange={(e) => setFilters({ user_fingerprint: e.target.value })}
          >
            <option value="">All</option>
            {(options?.user_fingerprints ?? []).map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <label>
          Start date
          <input
            type="date"
            value={filters.start_date}
            onChange={(e) => setFilters({ start_date: e.target.value })}
          />
        </label>
        <label>
          End date
          <input
            type="date"
            value={filters.end_date}
            onChange={(e) => setFilters({ end_date: e.target.value })}
          />
        </label>
      </div>
      <div className="filter-actions">
        <label className="demo-toggle">
          <input
            type="checkbox"
            checked={filters.demo}
            onChange={(e) => setFilters({ demo: e.target.checked })}
          />
          Synthetic demo mode (labeled)
        </label>
        <button type="button" onClick={resetFilters}>
          Reset filters
        </button>
      </div>
      {error ? <p className="error-text">{error}</p> : null}
    </section>
  );
}
