import { NavLink, Route, Routes } from "react-router-dom";

import { AuthBar } from "./components/AuthBar";
import { DashboardView } from "./components/DashboardView";
import { FilterBar } from "./components/FilterBar";
import { DrilldownPage } from "./pages/DrilldownPage";
import { AuthProvider } from "./state/AuthContext";
import { FiltersProvider } from "./state/FiltersContext";

const primaryNav = [
  { path: "/", label: "Bedrock Overview" },
  { path: "/models", label: "Models" },
  { path: "/applications", label: "Applications" },
  { path: "/users", label: "Users" },
  { path: "/prompts", label: "Prompts" },
  { path: "/latency", label: "Latency" },
  { path: "/rag", label: "Knowledge Bases / RAG" },
  { path: "/anomalies", label: "Cost Anomalies" },
  { path: "/recommendations", label: "Remediations" },
  { path: "/optimization-tracking", label: "Optimization Tracking" },
  { path: "/drilldown", label: "Cost Drill-down" },
];

const secondaryNav = [
  { path: "/agents", label: "AgentCore / Agents" },
  { path: "/storage", label: "S3 & Vector Storage" },
  { path: "/simulator", label: "Savings Simulator" },
  { path: "/graph", label: "Dependency Graph" },
  { path: "/coverage", label: "Data Coverage" },
];

export function App(): JSX.Element {
  return (
    <AuthProvider>
      <FiltersProvider>
        <div className="app-shell">
          <header>
            <h1>AWS AI Lens</h1>
            <p>
              Bedrock-first FinOps: spend, tokens, cache, latency, RAG, anomalies, and
              developer-ready remediations — with AgentCore, S3, and vector analytics under
              secondary navigation. Enable <strong>Synthetic demo mode</strong> below if the API
              has no live snapshots yet.
            </p>
          </header>
          <AuthBar />
          <FilterBar />
          <nav aria-label="Bedrock primary">
            {primaryNav.map((item) => (
              <NavLink
                key={item.path}
                to={item.path}
                className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
                end={item.path === "/"}
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
          <nav className="nav-secondary" aria-label="Secondary lenses">
            <span className="nav-section-label">Secondary</span>
            {secondaryNav.map((item) => (
              <NavLink
                key={item.path}
                to={item.path}
                className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
          <main>
            <Routes>
              <Route
                path="/"
                element={
                  <DashboardView
                    view="overview"
                    title="Bedrock Cost Overview"
                    description="Total Bedrock expenditure, daily/monthly trends, tokens, cache, latency, RAG spend, anomalies, and optimization opportunities."
                    exportView="overview"
                    enableDrilldown
                  />
                }
              />
              <Route
                path="/models"
                element={
                  <DashboardView
                    view="models"
                    title="Cost by Model"
                    description="Bedrock model spend breakdown with cost-basis labels and latency join when available."
                    exportView="models"
                    enableDrilldown
                  />
                }
              />
              <Route
                path="/applications"
                element={
                  <DashboardView
                    view="applications"
                    title="Most Expensive Applications"
                    description="Application and environment attribution from FinOps tags and telemetry."
                    exportView="applications"
                    enableDrilldown
                  />
                }
              />
              <Route
                path="/users"
                element={
                  <DashboardView
                    view="users"
                    title="Most Expensive Users"
                    description="Pseudonymous HMAC fingerprints only — shared roles never become end-user identities."
                    exportView="users"
                    enableDrilldown
                  />
                }
              />
              <Route
                path="/prompts"
                element={
                  <DashboardView
                    view="prompts"
                    title="Prompt Templates & Components"
                    description="Expensive templates, token components, and cache efficiency. Raw prompts are never returned."
                    exportView="prompts"
                    requirePromptAccess
                    enableDrilldown
                  />
                }
              />
              <Route
                path="/agents"
                element={
                  <DashboardView
                    view="agents"
                    title="Agent Execution Analytics"
                    description="AgentCore and agent traces, estimated spend, incomplete traces, and latency waterfalls."
                    exportView="agents"
                  />
                }
              />
              <Route
                path="/latency"
                element={
                  <DashboardView
                    view="latency"
                    title="Model Latency Percentiles"
                    description="P50/P95/P99 and error rates without fabricating global averages from series percentiles."
                    exportView="latency"
                  />
                }
              />
              <Route
                path="/rag"
                element={
                  <DashboardView
                    view="rag"
                    title="Knowledge Base and RAG Expenditure"
                    description="Retrieval context size, empty rates, and estimated RAG / KB spend."
                    exportView="rag"
                  />
                }
              />
              <Route
                path="/storage"
                element={
                  <DashboardView
                    view="storage"
                    title="S3 and Vector Storage"
                    description="AI artifact and vector backend footprint with reclaimable estimates."
                    exportView="storage"
                  />
                }
              />
              <Route
                path="/anomalies"
                element={
                  <DashboardView
                    view="anomalies"
                    title="Top Cost Anomalies"
                    description="Growth spikes and expensive patterns — drill into models, apps, users, or invocations."
                    exportView="anomalies"
                    enableDrilldown
                  />
                }
              />
              <Route
                path="/recommendations"
                element={
                  <DashboardView
                    view="recommendations"
                    title="Developer Remediations"
                    description="Evidence-backed findings with code/config changes, latency impact, risks, validation, and projected savings ranges — never guaranteed or auto-applied."
                    exportView="recommendations"
                    showRemediationDetails
                  />
                }
              />
              <Route
                path="/optimization-tracking"
                element={
                  <DashboardView
                    view="optimization_tracking"
                    title="Before / After Optimization Tracking"
                    description="Operator-captured baseline and post-change spend windows to measure realized savings."
                    exportView="optimization_tracking"
                  />
                }
              />
              <Route
                path="/simulator"
                element={
                  <DashboardView
                    view="simulator"
                    title="Savings Simulator"
                    description="What-if model, token, cache, agent, and RAG scenarios. Do not stack with allocated findings."
                    exportView="simulator"
                  />
                }
              />
              <Route
                path="/graph"
                element={
                  <DashboardView
                    view="graph"
                    title="Resource Dependency Graph"
                    description="Inventory edges with confirmed vs inferred confidence."
                    exportView="graph"
                  />
                }
              />
              <Route
                path="/coverage"
                element={
                  <DashboardView
                    view="coverage"
                    title="Data Coverage and Configuration"
                    description="Lens snapshot coverage, read-only posture, and auth/demo configuration."
                    exportView="coverage"
                  />
                }
              />
              <Route path="/drilldown" element={<DrilldownPage />} />
            </Routes>
          </main>
        </div>
      </FiltersProvider>
    </AuthProvider>
  );
}
