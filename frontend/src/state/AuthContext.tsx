import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { fetchAuthMe, getStoredToken, setStoredToken } from "../api/client";
import type { AuthMeResponse } from "../types/api";

interface AuthContextValue {
  token: string;
  me: AuthMeResponse | null;
  error: string | null;
  setToken: (token: string) => void;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }): JSX.Element {
  const [token, setTokenState] = useState(getStoredToken);
  const [me, setMe] = useState<AuthMeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const profile = await fetchAuthMe();
      setMe(profile);
      setError(null);
    } catch (err) {
      setMe(null);
      setError(err instanceof Error ? err.message : "auth failed");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [token, refresh]);

  const setToken = useCallback((value: string) => {
    setStoredToken(value);
    setTokenState(value);
  }, []);

  const value = useMemo(
    () => ({ token, me, error, setToken, refresh }),
    [token, me, error, setToken, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth requires AuthProvider");
  return ctx;
}
