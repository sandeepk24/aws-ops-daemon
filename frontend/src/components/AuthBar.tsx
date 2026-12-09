import { useAuth } from "../state/AuthContext";
import { useFilters } from "../state/FiltersContext";

export function AuthBar(): JSX.Element {
  const { token, me, error, setToken, refresh } = useAuth();
  const { setFilters } = useFilters();

  return (
    <section className="auth-bar">
      <label>
        API token
        <input
          type="password"
          value={token}
          placeholder="Bearer token (optional when api.auth_enabled=false)"
          onChange={(e) => setToken(e.target.value)}
        />
      </label>
      <div className="auth-meta">
        {me ? (
          <span>
            Signed in as <strong>{me.username}</strong> · role <code>{me.role}</code>
            {me.auth_enabled ? "" : " · auth disabled (dev)"}
            {me.prompt_analytics_allowed ? "" : " · prompts restricted"}
            {me.demo_mode_configured ? " · server demo_mode on" : ""}
          </span>
        ) : (
          <span className="muted">Waiting for API auth profile…</span>
        )}
      </div>
      {error ? (
        <div className="connection-banner">
          <strong>API unreachable or auth failed.</strong> {error}
          <div className="error-actions">
            <button type="button" onClick={() => void refresh()}>
              Retry connection
            </button>
            <button type="button" onClick={() => setFilters({ demo: true })}>
              Enable synthetic demo mode
            </button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
