import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the page on :5173 and sends /api to the Python server (`uv run bna web --dev`).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8502" } },
  build: { outDir: "dist", chunkSizeWarningLimit: 1500 },
});
