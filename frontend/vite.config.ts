import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Only proxy API prefixes that do NOT collide with React Router paths
    // (/prompts, /recommendations, /latency, /rag, /storage are UI routes).
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/health": "http://127.0.0.1:8080",
      "/config": "http://127.0.0.1:8080",
      "/status": "http://127.0.0.1:8080",
    },
  },
  preview: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/health": "http://127.0.0.1:8080",
      "/config": "http://127.0.0.1:8080",
      "/status": "http://127.0.0.1:8080",
    },
  },
});
