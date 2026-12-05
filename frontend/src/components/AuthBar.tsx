import { useAuth } from "../state/AuthContext";

export function AuthBar(): JSX.Element {
  const { token, me, error, setToken } = useAuth();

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
          </span>
        ) : (
          <span className="muted">Not authenticated</span>
        )}
        {error ? <span className="error-text"> {error}</span> : null}
      </div>
    </section>
  );
}
