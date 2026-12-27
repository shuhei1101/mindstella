import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { useWorkspaceRule } from "@/features/settings/workspace-rule/use-workspace-rule";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { stubRule } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";
const R2 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| タスク | 完了の前に結果を記載する | D-2 |\n";

const R3 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 資料 | 出典の URL を添える | D-3 |\n";

const STAGED = { id: "E-1", target: "local-rule", op: "set", key: "body", value: R3, before: R1, base: null, created: "2026-12-05T00:00:00+00:00" };

/** 原本のパス */
const ORIGINAL = "/repo/plugins/mindstella/content/workspace-rules.md";

describe("useWorkspaceRule", () => {
  // 指定したルールの本文・状態と、保存待ちの本文を返却する（正常系）
  test.each([
    { rule: "local" as const, content: R1, state: "file", staged: R3 },
    { rule: "workspace" as const, content: R2, state: "linked", staged: null },
  ])("use_workspace_rule ($rule)", async ({ rule, content, state, staged }) => {
    // 準備
    const requested: string[] = [];
    server.use(
      http.get("*/api/rules/:rule", ({ params }) => {
        requested.push(String(params["rule"]));
        return HttpResponse.json(params["rule"] === "local" ? { content: R1, path: "/ws/CLAUDE.local.md", state: "file", link_to: null } : { content: R2, path: "/ws/CLAUDE.md", state: "linked", link_to: ORIGINAL });
      }),
      http.get("*/api/edits", () => HttpResponse.json({ items: [STAGED], count: 1 })),
    );
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ rule: useWorkspaceRule(rule), edits: useRecords().edits }) });
    // 検証
    await waitFor(() => { expect(result.current.rule.content).toBe(content); });
    await waitFor(() => { expect(result.current.edits).toHaveLength(1); });
    expect([result.current.rule.state, result.current.rule.staged, result.current.rule.blocked]).toEqual([state, staged, null]);
    expect(requested).toEqual([rule]);
  });

  // 状態ごとにコピーするパスを決める（正常系）
  test.each([
    { name: "local_file", rule: "local" as const, state: "file" as const, link_to: null, expected: "/ws/a.md" },
    { name: "local_missing", rule: "local" as const, state: "missing" as const, link_to: null, expected: "/ws/a.md" },
    { name: "workspace_linked", rule: "workspace" as const, state: "linked" as const, link_to: ORIGINAL, expected: ORIGINAL },
    { name: "workspace_file", rule: "workspace" as const, state: "file" as const, link_to: null, expected: "/ws/a.md" },
    { name: "workspace_other_link", rule: "workspace" as const, state: "file" as const, link_to: "/other.md", expected: "/other.md" },
    { name: "workspace_broken", rule: "workspace" as const, state: "broken" as const, link_to: ORIGINAL, expected: ORIGINAL },
    { name: "workspace_missing", rule: "workspace" as const, state: "missing" as const, link_to: null, expected: null },
  ])("use_workspace_rule_when_copy_path ($name)", async ({ rule, state, link_to, expected }) => {
    // 準備
    stubRule({ rule, state, link_to, path: "/ws/a.md" });
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => useWorkspaceRule(rule) });
    // 検証
    await waitFor(() => { expect(result.current.loaded).toBe(true); });
    expect(result.current.copyPath).toBe(expected);
  });

  // ローカルルールの編集を溜める（正常系）
  test("use_workspace_rule_when_stage", async () => {
    // 準備
    const posted: unknown[] = [];
    server.use(
      http.post("*/api/edits", async ({ request }) => {
        posted.push(await request.json());
        return HttpResponse.json({ id: "E-1", target: "local-rule", count: 1 }, { status: 201 });
      }),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: () => useWorkspaceRule("local") });
    const done = vi.fn();
    // 実行
    act(() => { result.current.onStage({ text: R2, done }); });
    // 検証
    await waitFor(() => { expect(done).toHaveBeenCalledTimes(1); });
    expect(posted).toEqual([{ op: "set", target: "local-rule", key: "body", value: R2 }]);
  });

  // 保存で書き込めなかった理由を返却する（正常系）
  test("use_workspace_rule_when_blocked", async () => {
    // 準備
    server.use(http.get("*/api/edits", () => HttpResponse.json({ items: [STAGED], count: 1 })));
    useEditSessionStore.setState({ blocked: [{ id: "E-1", reason: "changed", detail: "溜めた後に CLAUDE.local.md が書き換わりました", refs: [] }] });
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => useWorkspaceRule("local") });
    // 検証
    await waitFor(() => { expect(result.current.blocked).toBe("溜めた後に CLAUDE.local.md が書き換わりました"); });
  });
});
