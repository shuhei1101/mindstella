// @vitest-environment node
import { fileURLToPath } from "node:url";

import { ESLint, Linter } from "eslint";
import tseslint from "typescript-eslint";
import { describe, expect, test } from "vitest";

/** リポジトリの直下 */
const ROOT = fileURLToPath(new URL("../../../../", import.meta.url));

/** ファイル名に適用される no-restricted-syntax の指定だけで JSX の断片を検査し、誤りの数を返却する */
const errorsOf = async ({ file, jsx }: { file: string; jsx: string }): Promise<number> => {
  const { rules } = (await new ESLint({ cwd: ROOT }).calculateConfigForFile(file)) as { rules: Record<string, Linter.RuleEntry> };
  const entry = rules["no-restricted-syntax"];
  if (entry === undefined) throw new Error("no-restricted-syntax の設定がありません");
  const messages = new Linter({ configType: "flat" }).verify(
    `const a = ${jsx};`,
    [{ files: ["**/*.tsx"], languageOptions: { parser: tseslint.parser, parserOptions: { ecmaFeatures: { jsx: true } } }, rules: { "no-restricted-syntax": entry } }],
    "sample.tsx",
  );
  return messages.filter((message) => message.ruleId === "no-restricted-syntax").length;
};

describe("eslint.config.js のアイコンのみのボタンの title の検出", () => {
  // ActionIcon の title を誤りにし、data-tooltip は合格にする（正常系）
  test.each([
    { name: "component", file: "frontend/src/shared/components/topbar.tsx" },
    { name: "record_text", file: "frontend/src/shared/components/record-text.tsx" },
    { name: "story", file: "frontend/src/shared/components/tooltip-layer.stories.tsx" },
    { name: "test", file: "frontend/src/shared/components/topbar.test.tsx" },
  ])("tooltips_lint ($name)", async ({ file }) => {
    // 実行・検証
    expect(await errorsOf({ file, jsx: '<ActionIcon aria-label="閉じる" title="閉じる" />' })).toBe(1);
    expect(await errorsOf({ file, jsx: '<ActionIcon aria-label="閉じる" data-tooltip="閉じる" />' })).toBe(0);
  });
});
