import { NavLink, Route, Routes } from "react-router-dom";

import { AuthBar } from "./components/AuthBar";
import { DashboardView } from "./components/DashboardView";
import { FilterBar } from "./components/FilterBar";
import { DrilldownPage } from "./pages/DrilldownPage";
import { AuthProvider } from "./state/AuthContext";
import { FiltersProvider } from "./state/FiltersContext";

const navItems = [
  { path: "/", label: "Executive Overview" },
  { path: "/models", label: "Model Cost Explorer" },
  { path: "/applications", label: "Application Analytics" },
  { path: "/users", label: "User Analytics" },
  { path: "/prompts", label: "Prompt Analytics" },
  { path: "/agents", label: "Agent Execution" },
  { path: "/latency", label: "Latency & Performance" },
  { path: "/rag", label: "Knowledge Base / RAG" },
  { path: "/storage", label: "S3 & Vector Storage" },
  { path: "/anomalies", label: "Cost Anomalies" },
  { path: "/recommendations", label: "Recommendations" },
  { path: "/simulator", label: "Savings Simulator" },
  { path: "/graph", label: "Dependency Graph" },
  { path: "/coverage", label: "Data Coverage" },
  { path: "/drilldown", label: "Cost Drill-down" },
];

export function App(): JSX.Element {
  return (
    <AuthProvider>
      <FiltersProvider>
        <div className="app-shell">
          <header>
            <h1>AWS AI Lens</h1>
            <p>
              FinOps, AgentOps, prompts, RAG, latency, and storage — actual vs estimated costs,
              missing-data states, and projected recommendations (never auto-applied).
            </p>
          </header>
          <AuthBar />
          <FilterBar />
          <nav>
            {navItems.map((item) => (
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
          <main>
            <Routes>
              <Route
                path="/"
                element={
                  <DashboardView
                    view="overview"
                    title="Executive Overview"
                    description="Cross-lens spend posture with explicitly labeled actual and estimated costs."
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
                    title="Model Cost Explorer"
                    description="Spend and usage by model with cost-basis labels."
                    exportView="models"
                  />
                }
              />
              <Route
                path="/applications"
                element={
                  <DashboardView
                    view="applications"
                    title="Application Analytics"
                    description="Application and environment attribution from FinOps tags."
                    exportView="applications"
                  />
                }
              />
              <Route
                path="/users"
                element={
                  <DashboardView
                    view="users"
                    title="User Analytics"
                    description="Pseudonymous HMAC fingerprints only — shared roles never become end-user identities."
                    exportView="users"
                  />
                }
              />
              <Route
                path="/prompts"
                element={
                  <DashboardView
                    view="prompts"
                    title="Prompt Analytics"
                    description="Restricted prompt/template analytics. Raw prompts are never returned."
                    exportView="prompts"
                    requirePromptAccess
                  />
                }
              />
              <Route
                path="/agents"
                element={
                  <DashboardView
                    view="agents"
                    title="Agent Execution Analytics"
                    description="Agent traces, estimated spend, incomplete traces, and latency waterfalls."
                    exportView="agents"
                  />
                }
              />
              <Route
                path="/latency"
                element={
                  <DashboardView
                    view="latency"
                    title="Latency and Performance"
                    description="Percentiles and error rates without fabricating global averages."
                    exportView="latency"
                  />
                }
              />
              <Route
                path="/rag"
                element={
                  <DashboardView
                    view="rag"
                    title="Knowledge Base and RAG Analytics"
                    description="Retrieval context size, empty rates, and estimated RAG spend."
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
                    title="Cost Anomalies"
                    description="Growth spikes, expensive models, and idle capacity signals."
                    exportView="anomalies"
                  />
                }
              />
              <Route
                path="/recommendations"
                element={
                  <DashboardView
                    view="recommendations"
                    title="Recommendations"
                    description="Deterministic YAML findings with confidence and projected savings ranges — never guaranteed."
                    exportView="recommendations"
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
