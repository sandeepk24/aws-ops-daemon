import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/health": "http://127.0.0.1:8080",
      "/config": "http://127.0.0.1:8080",
      "/status": "http://127.0.0.1:8080",
      "/finops": "http://127.0.0.1:8080",
      "/prompts": "http://127.0.0.1:8080",
      "/latency": "http://127.0.0.1:8080",
      "/rag": "http://127.0.0.1:8080",
      "/storage": "http://127.0.0.1:8080",
      "/agentops": "http://127.0.0.1:8080",
      "/inventory": "http://127.0.0.1:8080",
      "/recommendations": "http://127.0.0.1:8080",
    },
  },
});
