// PoC: vite.poc.config.ts に vite-plugin-singlefile と build.license を加えた書き出し用のビルド
import { defineConfig, mergeConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

import base from "./vite.poc.config";

export default mergeConfig(
  base,
  defineConfig({
    plugins: [viteSingleFile()],
    build: { outDir: "/tmp/mindstella-poc/export-build", emptyOutDir: true, license: { fileName: "licenses.md" } },
  }),
);
