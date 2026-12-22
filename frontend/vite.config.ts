import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The dashboard runs on :5173 and forwards every /api call to the Python backend.
// The browser only ever talks to one address, so no CORS setup is needed.
// Set STOCKPILOT_API to use a backend on another address.
const backend = process.env.STOCKPILOT_API ?? "http://127.0.0.1:8010";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: { "/api": backend },
  },
});
