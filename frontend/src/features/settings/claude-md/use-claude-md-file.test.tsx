import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { useClaudeMdFile } from "@/features/settings/claude-md/use-claude-md-file";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { claudeMdFileOf, claudeMdHandlers } from "@/testing/msw/claude-md";
import { stubEdits } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";
const R2 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| タスク | 完了の前に結果を記載する | D-2 |\n";
const R3 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 資料 | 出典の URL を添える | D-3 |\n";
const R4 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 図 | 左から右へ描く | D-4 |\n";

const ANCESTOR = "3f9a1c0b7e42";
const LOCAL = claudeMdFileOf({ id: "local", scope: "workspace", path: "/w/ws/CLAUDE.local.md" });
const FILES = [claudeMdFileOf({ id: ANCESTOR, scope: "ancestor", path: "/w/CLAUDE.md" }), claudeMdFileOf({ id: "workspace", scope: "workspace", path: "/w/ws/CLAUDE.md" }), LOCAL];

const editOf = ({ target, value }: { target: string; value: string }) => ({ id: "E-1", target, op: "set", key: "body", value, before: null, base: null, created: "2026-12-28T00:00:00+00:00" });

/** 一覧と本文を返却し、本文を取得した `id` を記録する */
const stubFiles = (files: readonly ClaudeMdFile[] = FILES): string[] => {
  const requested: string[] = [];
  const contents: Record<string, string> = { local: R1, workspace: R2, [ANCESTOR]: R3 };
  server.use(
    http.get("*/api/claude-md/:id", ({ params }) => {
      const id = String(params["id"]);
      requested.push(id);
      return HttpResponse.json({ file: files.find((file) => file.id === id), content: contents[id] ?? null });
    }),
    ...claudeMdHandlers({ files }),
  );
  return requested;
};

afterEach(() => {
  useEditSessionStore.setState({ blocked: [] });
});

describe("useClaudeMdFile", () => {
  // 指定したファイルの値と本文、保存待ちの本文を返却する（正常系）
  test.each([
    { id: "local", content: R1, staged: null },
    { id: "workspace", content: R2, staged: null },
    { id: ANCESTOR, content: R3, staged: R4 },
  ])("use_claude_md_file ($id)", async ({ id, content, staged }) => {
    // 準備
    const requested = stubFiles();
    stubEdits([editOf({ target: "claude-md:/w/CLAUDE.md", value: R4 })]);
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ opened: useClaudeMdFile(id), edits: useRecords().edits }) });
    // 検証
    await waitFor(() => { expect(result.current.opened.content).toBe(content); });
    await waitFor(() => { expect(result.current.edits).toHaveLength(1); });
    expect([result.current.opened.file?.id, result.current.opened.staged, result.current.opened.blocked]).toEqual([id, staged, null]);
    expect(requested).toEqual([id]);
  });

  // 本文を参照できない場合は取得しない（正常系）
  test.each<{ name: string; id: string; patch: Partial<ClaudeMdFile>; editable: boolean; notFound: boolean }>([
    { name: "missing", id: "local", patch: { status: "missing" }, editable: true, notFound: false },
    { name: "missing_not_writable", id: "local", patch: { status: "missing", writable: false }, editable: false, notFound: false },
    { name: "unreadable", id: "local", patch: { status: "unreadable", reason: "permission" }, editable: false, notFound: false },
    { name: "not_found", id: "0123456789ab", patch: {}, editable: false, notFound: true },
  ])("use_claude_md_file_when_no_body ($name)", async ({ id, patch, editable, notFound }) => {
    // 準備
    const requested = stubFiles([{ ...LOCAL, ...patch }]);
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => useClaudeMdFile(id) });
    // 検証
    await waitFor(() => { expect(result.current.notFound || result.current.loaded).toBe(true); });
    await act(() => Promise.resolve());
    expect([result.current.editable, result.current.notFound, result.current.content]).toEqual([editable, notFound, null]);
    expect(requested).toEqual([]);
  });

  // 編集した本文を、一覧の向け先で溜める（正常系）
  test("use_claude_md_file_when_stage", async () => {
    // 準備
    stubFiles();
    const posted: unknown[] = [];
    server.use(
      http.post("*/api/edits", async ({ request }) => {
        posted.push(await request.json());
        return HttpResponse.json({ id: "E-1", target: "claude-md:/w/CLAUDE.md", count: 1 }, { status: 201 });
      }),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: () => useClaudeMdFile(ANCESTOR) });
    await waitFor(() => { expect(result.current.loaded).toBe(true); });
    const done = vi.fn();
    // 実行
    act(() => { result.current.onStage({ text: R2, done }); });
    // 検証
    await waitFor(() => { expect(done).toHaveBeenCalledTimes(1); });
    expect(posted).toEqual([{ op: "set", target: "claude-md:/w/CLAUDE.md", key: "body", value: R2 }]);
  });

  // 保存で書き込めなかった理由を返却する（正常系）
  test("use_claude_md_file_when_blocked", async () => {
    // 準備
    stubFiles();
    stubEdits([editOf({ target: "local-rule", value: R3 })]);
    useEditSessionStore.setState({ blocked: [{ id: "E-1", reason: "changed", detail: "溜めた後に CLAUDE.local.md が書き換わりました", refs: [] }] });
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => useClaudeMdFile("local") });
    // 検証
    await waitFor(() => { expect(result.current.blocked).toBe("溜めた後に CLAUDE.local.md が書き換わりました"); });
  });
});
