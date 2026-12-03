import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: Vite proxies /api to the AURA-SHIELD FastAPI backend.
// Build: output goes to backend/static so FastAPI serves the whole app on one port.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8001" } },
  build: { outDir: "../backend/static", emptyOutDir: true, chunkSizeWarningLimit: 1500 },
});
