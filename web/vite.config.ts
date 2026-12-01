// Builds the page into src/taw/web/static/ (design.md 5.24); `npm run dev` forwards the API to taw-api.
import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

const API = "http://127.0.0.1:8000";
const forwarded = ["/ui/", "/tasks", "/actions", "/memory", "/skills", "/models", "/attachments",
  "/enterprise", "/orchestration", "/capsules", "/browser", "/health"];

export default defineConfig({
  plugins: [vue()],
  base: "/",
  build: {
    outDir: "../src/taw/web/static",
    emptyOutDir: true,
    assetsDir: "assets",
    modulePreload: { polyfill: false }, // no inline script: the page keeps its strict CSP
    sourcemap: false,
  },
  server: { proxy: Object.fromEntries(forwarded.map((path) => [path, API])) },
});
