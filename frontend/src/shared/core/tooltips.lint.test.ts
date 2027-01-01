// @vitest-environment node
import { describe, expect, test } from "vitest";

import { lintErrorsOf } from "@/testing/lint-rule";

/** アイコンのみのボタンの title を検出する規則 */
const RULE = "no-restricted-syntax";

describe("eslint.config.js のアイコンのみのボタンの title の検出", () => {
  // ActionIcon の title を誤りにし、data-tooltip は合格にする（正常系）
  test.each([
    { name: "component", file: "frontend/src/shared/components/topbar.tsx" },
    { name: "record_text", file: "frontend/src/shared/components/record-text.tsx" },
    { name: "story", file: "frontend/src/shared/components/tooltip-layer.stories.tsx" },
    { name: "test", file: "frontend/src/shared/components/topbar.test.tsx" },
  ])("tooltips_lint ($name)", async ({ file }) => {
    // 実行・検証
    expect(await lintErrorsOf({ file, rule: RULE, code: 'const a = <ActionIcon aria-label="閉じる" title="閉じる" />;' })).toBe(1);
    expect(await lintErrorsOf({ file, rule: RULE, code: 'const a = <ActionIcon aria-label="閉じる" data-tooltip="閉じる" />;' })).toBe(0);
  });
});
