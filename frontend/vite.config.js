import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: { outDir: "../backend/static", emptyOutDir: true },
  test: { environment: "jsdom", globals: true },
  server: { proxy: { "/api": "http://localhost:8000" } },
});
