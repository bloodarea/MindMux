import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const webRoot = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  root: path.join(webRoot, "src"),
  plugins: [react()],
  base: "./",
  build: {
    outDir: path.join(webRoot, "dist"),
    emptyOutDir: true,
  },
  server: {
    port: 3000,
    strictPort: true,
    proxy: {
      // 浏览器里单独跑前端（不走 Tauri）时，把 /api 代理到本地 Python 桥接服务
      "/api": { target: "http://127.0.0.1:17890", changeOrigin: true },
    },
  },
  resolve: {
    alias: {
      "@": path.join(webRoot, "src"),
    },
  },
  clearScreen: false,
  envPrefix: ["VITE_", "TAURI_"],
});
