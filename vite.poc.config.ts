// PoC: Tailwind を除いた構成で PoC の画面をビルドする（root は frontend/、入口は poc.html）
import babel from "@rolldown/plugin-babel";
import react, { reactCompilerPreset } from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const FRONTEND_DIR = fileURLToPath(new URL("./frontend", import.meta.url));

export default defineConfig({
  root: FRONTEND_DIR,
  base: "./",
  plugins: [react(), babel({ presets: [reactCompilerPreset()] })],
  resolve: { alias: { "@": `${FRONTEND_DIR}/src` } },
  build: { outDir: "/tmp/mindstella-poc/spa", emptyOutDir: true, rollupOptions: { input: `${FRONTEND_DIR}/poc.html` } },
});
