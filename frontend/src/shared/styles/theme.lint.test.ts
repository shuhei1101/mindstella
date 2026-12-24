// @vitest-environment node
import { fileURLToPath } from "node:url";

import { ESLint, Linter } from "eslint";
import tseslint from "typescript-eslint";
import { describe, expect, test } from "vitest";

/** リポジトリの直下 */
const ROOT = fileURLToPath(new URL("../../../../", import.meta.url));

/** テーマのファイル */
const THEME_FILE = "frontend/src/shared/styles/theme.ts";

/** テーマのファイルに適用される no-restricted-syntax の指定だけで断片を検査し、誤りの数を返却する */
const errorsOf = async (code: string): Promise<number> => {
  const { rules } = (await new ESLint({ cwd: ROOT }).calculateConfigForFile(THEME_FILE)) as { rules: Record<string, Linter.RuleEntry> };
  const entry = rules["no-restricted-syntax"];
  if (entry === undefined) throw new Error("no-restricted-syntax の設定がありません");
  const messages = new Linter({ configType: "flat" }).verify(
    code,
    [{ files: ["**/*.ts"], languageOptions: { parser: tseslint.parser }, rules: { "no-restricted-syntax": entry } }],
    "sample.ts",
  );
  return messages.filter((message) => message.ruleId === "no-restricted-syntax").length;
};

describe("eslint.config.js のテーマの cursorType の検出", () => {
  // cursorType の指定が無い・pointer でない・部品の既定の中のみにあるテーマを誤りにする（異常系）
  test.each([
    { name: "missing", code: "createTheme({});" },
    { name: "default", code: 'createTheme({ cursorType: "default" });' },
    { name: "nested", code: 'createTheme({ components: { cursorType: "pointer" } });' },
  ])("cursor_type_lint_error ($name)", async ({ code }) => {
    // 実行・検証
    expect(await errorsOf(code)).toBe(1);
  });

  // cursorType が pointer のテーマは合格にする（正常系）
  test("cursor_type_lint_ok", async () => {
    // 実行・検証
    expect(await errorsOf('createTheme({ cursorType: "pointer" });')).toBe(0);
  });

  // テーマのファイルでも enum を誤りにする（異常系）
  test("cursor_type_lint_enum", async () => {
    // 実行・検証
    expect(await errorsOf("enum A { B }")).toBe(1);
  });
});
