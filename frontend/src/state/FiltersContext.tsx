import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import type { GlobalFilterState } from "../types/api";

const DEFAULT_FILTERS: GlobalFilterState = {
  account_id: "",
  region: "",
  environment: "",
  application: "",
  model: "",
  user_fingerprint: "",
  start_date: "",
  end_date: "",
  // Default on so tabs render labeled synthetic data before live snapshots exist.
  // Turn off (or set api.demo_mode false and uncheck) for live-only views.
  demo: true,
  page: 1,
  page_size: 25,
  sort_by: "amount_usd",
  sort_dir: "desc",
};

interface FiltersContextValue {
  filters: GlobalFilterState;
  setFilters: (patch: Partial<GlobalFilterState>) => void;
  resetFilters: () => void;
}

const FiltersContext = createContext<FiltersContextValue | null>(null);

export function FiltersProvider({ children }: { children: ReactNode }): JSX.Element {
  const [filters, setFilterState] = useState<GlobalFilterState>(DEFAULT_FILTERS);

  const setFilters = useCallback((patch: Partial<GlobalFilterState>) => {
    setFilterState((prev) => ({
      ...prev,
      ...patch,
      page: patch.page ?? (patch.sort_by || patch.sort_dir || patch.demo !== undefined ? 1 : prev.page),
    }));
  }, []);

  const resetFilters = useCallback(() => setFilterState(DEFAULT_FILTERS), []);

  const value = useMemo(
    () => ({ filters, setFilters, resetFilters }),
    [filters, setFilters, resetFilters],
  );

  return <FiltersContext.Provider value={value}>{children}</FiltersContext.Provider>;
}

export function useFilters(): FiltersContextValue {
  const ctx = useContext(FiltersContext);
  if (!ctx) throw new Error("useFilters requires FiltersProvider");
  return ctx;
}
