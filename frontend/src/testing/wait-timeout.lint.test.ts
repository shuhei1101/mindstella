import { Linter } from "eslint";
import tseslint from "typescript-eslint";
import { describe, expect, test } from "vitest";

import config from "../../../eslint.config.js";

/** テストのファイル名の glob（eslint.config.js のテストを対象にした設定の files） */
const TEST_GLOB = "frontend/src/**/*.test.{ts,tsx}";

/** eslint.config.js の no-restricted-syntax の設定（テストを対象にした指定） */
const restrictedSyntax = (): Linter.RuleEntry => {
  const entry = config.find((item) => item.files?.includes(TEST_GLOB))?.rules?.["no-restricted-syntax"];
  if (entry === undefined) throw new Error("テストを対象にした no-restricted-syntax の設定がありません");
  return entry;
};

/** コードの断片を no-restricted-syntax だけで検査し、誤りの数を返却する */
const errorsOf = (source: string): number => {
  const linter = new Linter({ configType: "flat" });
  const messages = linter.verify(source, [{ files: ["**/*.ts"], languageOptions: { parser: tseslint.parser }, rules: { "no-restricted-syntax": restrictedSyntax() } }], "sample.ts");
  return messages.filter((message) => message.ruleId === "no-restricted-syntax").length;
};

describe("eslint.config.js の待ちの上限の指定漏れの検出", () => {
  // 第 2 引数の無い待ちを誤りにする（正常系）
  test.each(["vi.waitFor(f);", "vi.waitUntil(f);"])("wait_timeout_lint_error (%s)", (source) => {
    // 実行・検証
    expect(errorsOf(source)).toBe(1);
  });

  // 上限を指定した待ちと Testing Library の待ちは合格にする（正常系）
  test.each(["vi.waitFor(f, WAIT_TIMEOUT_MS);", "waitFor(f);"])("wait_timeout_lint_ok (%s)", (source) => {
    // 実行・検証
    expect(errorsOf(source)).toBe(0);
  });

  // 既存の検出をテストでも維持する（正常系）
  test("wait_timeout_lint_keeps_enum", () => {
    // 実行・検証
    expect(errorsOf("enum A { B }")).toBe(1);
  });
});
