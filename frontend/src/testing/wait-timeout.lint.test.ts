// @vitest-environment node
import { describe, expect, test } from "vitest";

import { lintErrorsOf } from "@/testing/lint-rule";

/** テストのファイルに適用される no-restricted-syntax の指定だけで断片を検査し、誤りの数を返却する */
const errorsOf = async (code: string): Promise<number> => lintErrorsOf({ file: "frontend/src/testing/wait-timeout.lint.test.ts", rule: "no-restricted-syntax", code });

describe("eslint.config.js の待ちの上限の指定漏れの検出", () => {
  // 第 2 引数の無い待ちを誤りにする（正常系）
  test.each(["vi.waitFor(f);", "vi.waitUntil(f);"])("wait_timeout_lint_error (%s)", async (source) => {
    // 実行・検証
    expect(await errorsOf(source)).toBe(1);
  });

  // 上限を指定した待ちと Testing Library の待ちは合格にする（正常系）
  test.each(["vi.waitFor(f, WAIT_TIMEOUT_MS);", "waitFor(f);"])("wait_timeout_lint_ok (%s)", async (source) => {
    // 実行・検証
    expect(await errorsOf(source)).toBe(0);
  });

  // 既存の検出をテストでも維持する（正常系）
  test("wait_timeout_lint_keeps_enum", async () => {
    // 実行・検証
    expect(await errorsOf("enum A { B }")).toBe(1);
  });
});
