// React の側の単体テスト（Vitest + Testing Library）の設定。ブラウザーの API を直接呼ぶモジュールの `*.browser.test.ts` は、実ブラウザー（Chromium と WebKit）のプロジェクトで、`tools/` のスクリプトのテストは Node のプロジェクトで回す
import react from "@vitejs/plugin-react";
import { playwright } from "@vitest/browser-playwright";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const SRC_DIR = fileURLToPath(new URL("./frontend/src", import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": SRC_DIR } },
  test: {
    // 1 つのテストの上限（ミリ秒）。テスト実行方法（TP-489-1）の TL-2 の `limits.test_timeout_sec` と同じ値にする。
    // `WAIT_TIMEOUT_MS`（50 秒）より長くして、待ちの上限が先にエラーになるようにし、ランナーの無出力の時間の上限（360 秒）より短くする
    testTimeout: 120_000,
    // 全件実行のメモリを減らすための、同時に動かすワーカー数の上限。8 コアで 4 になる。実測は、7（既定）が 53 秒・2.8GB、4 が 84 秒・1.6GB、3 が 95 秒・1.3GB
    maxWorkers: "50%",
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
      {
        extends: true,
        test: {
          name: "node",
          environment: "node",
          include: ["tests/unit/tools/**/*.test.mjs"],
        },
      },
    ],
  },
});
