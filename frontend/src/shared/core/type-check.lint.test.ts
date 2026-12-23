// @vitest-environment node
import { fileURLToPath } from "node:url";

import { ESLint, Linter } from "eslint";
import { describe, expect, test } from "vitest";

/** リポジトリの直下 */
const ROOT = fileURLToPath(new URL("../../../../", import.meta.url));

/** ESLint の設定で、誤りを表す重さ */
const ERROR = 2;

/** 規則の指定のうち、重さ */
const severityOf = (entry: Linter.RuleEntry | undefined): unknown => (Array.isArray(entry) ? entry[0] : entry);

describe("eslint.config.js の型検査の規則", () => {
  // ファイルの種類によらず誤りの指定にする（正常系）
  test.each([
    { name: "component", file: "frontend/src/shared/components/topbar.tsx" },
    { name: "record_text", file: "frontend/src/shared/components/record-text.tsx" },
    { name: "story", file: "frontend/src/shared/components/tooltip-layer.stories.tsx" },
    { name: "test", file: "frontend/src/shared/components/topbar.test.tsx" },
  ])("type_check_lint_files ($name)", async ({ file }) => {
    // 実行
    const { rules } = (await new ESLint({ cwd: ROOT }).calculateConfigForFile(file)) as Pick<Linter.Config, "rules">;
    // 検証
    expect(severityOf(rules?.["@typescript-eslint/switch-exhaustiveness-check"])).toBe(ERROR);
    expect(severityOf(rules?.["@typescript-eslint/no-unnecessary-condition"])).toBe(ERROR);
    expect(rules?.["@typescript-eslint/consistent-type-assertions"]).toEqual([ERROR, { assertionStyle: "as", objectLiteralTypeAssertions: "never" }]);
  });
});
