import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { useWorkspaceRule } from "@/features/settings/workspace-rule/use-workspace-rule";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";
const R2 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| タスク | 完了の前に結果を記載する | D-2 |\n";

const STAGED = { id: "E-1", target: "workspace-rule", op: "set", key: "body", value: R2, before: R1, base: null, created: "2026-12-05T00:00:00+00:00" };

describe("useWorkspaceRule", () => {
  // 本文と保存待ちの本文を返却する（正常系）
  test("use_workspace_rule", async () => {
    // 準備
    server.use(
      http.get("*/api/workspace-rule", () => HttpResponse.json({ content: R1 })),
      http.get("*/api/edits", () => HttpResponse.json({ items: [STAGED], count: 1 })),
    );
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: useWorkspaceRule });
    // 検証
    await waitFor(() => { expect(result.current.content).toBe(R1); });
    await waitFor(() => { expect(result.current.staged).toBe(R2); });
    expect(result.current.blocked).toBeNull();
  });

  // ワークスペースルールの編集を溜める（正常系）
  test("use_workspace_rule_when_stage", async () => {
    // 準備
    const posted: unknown[] = [];
    server.use(
      http.post("*/api/edits", async ({ request }) => {
        posted.push(await request.json());
        return HttpResponse.json({ id: "E-1", target: "workspace-rule", count: 1 }, { status: 201 });
      }),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useWorkspaceRule });
    const done = vi.fn();
    // 実行
    act(() => { result.current.onStage({ text: R2, done }); });
    // 検証
    await waitFor(() => { expect(done).toHaveBeenCalledTimes(1); });
    expect(posted).toEqual([{ op: "set", target: "workspace-rule", key: "body", value: R2 }]);
  });

  // 保存で書き込めなかった理由を返却する（正常系）
  test("use_workspace_rule_when_blocked", async () => {
    // 準備
    server.use(http.get("*/api/edits", () => HttpResponse.json({ items: [STAGED], count: 1 })));
    useEditSessionStore.setState({ blocked: [{ id: "E-1", reason: "changed", detail: "溜めた後に CLAUDE.md が書き換わりました", refs: [] }] });
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: useWorkspaceRule });
    // 検証
    await waitFor(() => { expect(result.current.blocked).toBe("溜めた後に CLAUDE.md が書き換わりました"); });
  });
});
