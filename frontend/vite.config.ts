import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The built page goes into the Python package, which serves it (python -m video2midi).
// For development, run `python -m video2midi --no-browser` and `npm run dev`; API calls are proxied.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "../video2midi/ui", emptyOutDir: true, chunkSizeWarningLimit: 600 },
  server: { proxy: { "/api": { target: "http://127.0.0.1:8732", headers: { host: "127.0.0.1:8732", origin: "http://127.0.0.1:8732" } } } },
});
