import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The built files are served by FastAPI under /ui, so every asset URL starts with /ui/.
// In development (`npm run dev`) the API lives on another port, so requests to it are
// forwarded: the page and the API then look like one origin, and no CORS setup is needed.
const API = "http://localhost:8000";

export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  server: {
    proxy: {
      "/companies": API,
      "/health": API,
      "/valuation-jobs": API,
      "/valuations": API,
      "/agent": API,
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/setupTests.ts"],
  },
});
