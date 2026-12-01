// React の側の単体テスト（Vitest + Testing Library）の設定。ブラウザーの API を直接呼ぶモジュールの `*.browser.test.ts` は、実ブラウザー（Chromium と WebKit）のプロジェクトで回す
import react from "@vitejs/plugin-react";
import { playwright } from "@vitest/browser-playwright";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const SRC_DIR = fileURLToPath(new URL("./frontend/src", import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": SRC_DIR } },
  test: {
    coverage: { include: ["frontend/src/**"], exclude: ["frontend/src/routes/**", "frontend/src/shared/api/generated/**"] },
    projects: [
      {
        extends: true,
        test: {
          name: "jsdom",
          environment: "jsdom",
          globals: true,
          include: ["frontend/src/**/*.test.{ts,tsx}"],
          exclude: ["**/node_modules/**", "**/*.browser.test.ts"],
          setupFiles: ["./frontend/src/testing/setup-tests.ts"],
        },
      },
      {
        extends: true,
        test: {
          name: "browser",
          include: ["frontend/src/**/*.browser.test.ts"],
          browser: { enabled: true, provider: playwright(), headless: true, instances: [{ browser: "chromium" }, { browser: "webkit" }] },
        },
      },
    ],
  },
});
