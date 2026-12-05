import { NavLink, Route, Routes } from "react-router-dom";

import { LensPage } from "./pages/LensPage";

const navItems = [
  { path: "/", label: "FinOps" },
  { path: "/agentops", label: "AgentOps" },
  { path: "/prompts", label: "Prompts" },
  { path: "/rag", label: "RAG" },
  { path: "/latency", label: "Latency" },
  { path: "/storage", label: "Storage" },
];

export function App(): JSX.Element {
  return (
    <div className="app-shell">
      <header>
        <h1>aws-ops-daemon</h1>
        <p>AWS AI Lens scaffold for Bedrock FinOps, AgentOps, prompts, RAG, latency, and storage.</p>
      </header>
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
              <LensPage
                lens="bedrock_finops"
                title="Bedrock FinOps"
                description="Cost, token-efficiency, and throughput posture dashboard placeholder."
              />
            }
          />
          <Route
            path="/agentops"
            element={
              <LensPage
                lens="agentops"
                title="AgentOps"
                description="Agent execution and tool-use monitoring placeholder."
              />
            }
          />
          <Route
            path="/prompts"
            element={
              <LensPage
                lens="prompt_analytics"
                title="Prompt Analytics"
                description="Prompt quality and prompt-to-outcome analysis placeholder."
              />
            }
          />
          <Route
            path="/rag"
            element={
              <LensPage
                lens="rag_optimization"
                title="RAG Optimization"
                description="Retrieval quality and context-efficiency analysis placeholder."
              />
            }
          />
          <Route
            path="/latency"
            element={
              <LensPage
                lens="latency_analysis"
                title="Latency Analysis"
                description="Latency distribution and bottleneck analysis placeholder."
              />
            }
          />
          <Route
            path="/storage"
            element={
              <LensPage
                lens="storage_optimization"
                title="Storage Optimization"
                description="AI S3 and vector-store footprint, lifecycle, and right-sizing placeholder."
              />
            }
          />
        </Routes>
      </main>
    </div>
  );
}
