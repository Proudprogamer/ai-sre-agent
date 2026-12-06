import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// The API (platform/, port 8000) has no /api prefix; the dev proxy strips it.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://localhost:8000", rewrite: (p) => p.replace(/^\/api/, "") } } },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/test/setup.ts"] },
});
