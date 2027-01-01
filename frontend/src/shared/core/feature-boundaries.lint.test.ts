// @vitest-environment node
import { describe, expect, test } from "vitest";

import { lintErrorsOf } from "@/testing/lint-rule";

/** 依存の向きの規則 */
const RULE = "boundaries/dependencies";

/** 検査するファイル（settings の機能） */
const SETTINGS_FILE = "frontend/src/features/settings/claude-md/claude-md-screen.tsx";

describe("eslint.config.js の機能同士の依存の検出", () => {
  // 別の機能への import を、書き方によらず誤りにする（正常系）
  test.each([
    { name: "value", code: 'import { ReplyForm } from "@/features/comments/shared/reply-form"; export const a = ReplyForm;' },
    { name: "type", code: 'import type { DetailHeaderProps } from "@/features/detail/detail-panel/components/detail-header"; export type A = DetailHeaderProps;' },
    { name: "re_export", code: 'export { ReplyForm } from "@/features/comments/shared/reply-form";' },
    { name: "dynamic", code: 'export const a = async () => import("@/features/comments/shared/reply-form");' },
    { name: "relative", code: 'import { ReplyForm } from "../../comments/shared/reply-form"; export const a = ReplyForm;' },
  ])("feature_boundaries_lint_when_other_feature ($name)", async ({ code }) => {
    // 実行・検証
    expect(await lintErrorsOf({ file: SETTINGS_FILE, rule: RULE, code })).toBe(1);
  });

  // 同じ機能の中と shared への import と、app から機能への import は合格にする（正常系）
  test.each([
    { name: "same_screen", file: SETTINGS_FILE, code: 'import { ClaudeMdInfo } from "@/features/settings/claude-md/components/claude-md-info"; export const a = ClaudeMdInfo;' },
    { name: "same_feature", file: SETTINGS_FILE, code: 'import { DisplaySettingsPanel } from "@/features/settings/display-settings/display-settings-panel"; export const a = DisplaySettingsPanel;' },
    { name: "shared", file: SETTINGS_FILE, code: 'import { Icon } from "@/shared/components/icon"; export const a = Icon;' },
    { name: "app", file: "frontend/src/app/preview-shell.tsx", code: 'import { ReplyForm } from "@/features/comments/shared/reply-form"; export const a = ReplyForm;' },
  ])("feature_boundaries_lint_when_allowed ($name)", async ({ file, code }) => {
    // 実行・検証
    expect(await lintErrorsOf({ file, rule: RULE, code })).toBe(0);
  });

  // shared から機能への import を誤りにする（正常系）
  test("feature_boundaries_lint_when_shared_to_feature", async () => {
    // 実行・検証
    expect(await lintErrorsOf({ file: "frontend/src/shared/components/icon.tsx", rule: RULE, code: 'import { ReplyForm } from "@/features/comments/shared/reply-form"; export const a = ReplyForm;' })).toBe(1);
  });
});
