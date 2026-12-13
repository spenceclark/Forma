import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser only ever talks to this origin; /api is proxied to the Python runtime (port 8100).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:8100", changeOrigin: false },
    },
  },
});
