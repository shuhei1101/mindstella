import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";

import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { useClaudeMdList, useTargetNames } from "@/shared/hooks/use-claude-md";
import { claudeMdFileOf, claudeMdHandlers } from "@/testing/msw/claude-md";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

const FILES = [claudeMdFileOf({ id: "3f9a1c0b7e42", scope: "ancestor", path: "/a/b/CLAUDE.md" }), claudeMdFileOf({ id: "local", scope: "workspace", path: "/a/b/ws/CLAUDE.local.md" })];

const problem = () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } });

/** 応答を、合図まで待たせる */
const createGate = () => {
  let open = (): void => {};
  const passed = new Promise<void>((resolve) => { open = resolve; });
  return { open: () => { open(); }, passed };
};

afterEach(() => {
  document.querySelector("#mindmap-data")?.remove();
  resetEmbeddedDataForTest();
});

describe("useClaudeMdList", () => {
  // 一覧と取得の状態を返却する（正常系）
  test("use_claude_md_list", async () => {
    // 準備
    const gate = createGate();
    server.use(
      http.get("*/api/claude-md", async () => {
        await gate.passed;
        return HttpResponse.json({ files: FILES });
      }),
    );
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: useClaudeMdList });
    // 検証（取得する前）
    expect([result.current.loaded, result.current.files]).toEqual([false, []]);
    // 実行
    gate.open();
    // 検証（取得した後）
    await waitFor(() => { expect(result.current.loaded).toBe(true); });
    expect(result.current.files).toEqual(FILES);
  });

  // 失敗の表示を再試行の間も保ち、取得済みの一覧は再取得の失敗で消さない（異常系）
  test.each([
    { name: "never_loaded", loadedFirst: false, failed: true, count: 0 },
    { name: "loaded_before", loadedFirst: true, failed: false, count: 2 },
  ])("use_claude_md_list_when_failed ($name)", async ({ loadedFirst, failed, count }) => {
    // 準備
    server.use(...(loadedFirst ? claudeMdHandlers({ files: FILES }) : [http.get("*/api/claude-md", problem)]));
    const { result } = await renderPreviewHook({ path: "/", useHook: useClaudeMdList });
    await waitFor(() => { expect([result.current.loaded, result.current.failed]).toEqual([loadedFirst, !loadedFirst]); });
    const gate = createGate();
    server.use(
      http.get("*/api/claude-md", async () => {
        await gate.passed;
        return problem();
      }),
    );
    // 実行
    act(() => { result.current.retry(); });
    // 検証（応答を待つ間）
    await waitFor(() => { expect(result.current.retrying).toBe(true); });
    expect([result.current.failed, result.current.files.length]).toEqual([failed, count]);
    // 検証（再び失敗した後）
    gate.open();
    await waitFor(() => { expect(result.current.retrying).toBe(false); });
    expect([result.current.failed, result.current.files.length]).toEqual([failed, count]);
  });

  // 配る書き出しでは取得しない（正常系）
  test("use_claude_md_list_when_embedded", async () => {
    // 準備
    const element = document.createElement("script");
    element.type = "application/json";
    element.id = "mindmap-data";
    element.textContent = '{"settings":{}}';
    document.body.append(element);
    const requested: string[] = [];
    server.use(
      http.get("*/api/claude-md", ({ request }) => {
        requested.push(request.url);
        return HttpResponse.json({ files: FILES });
      }),
    );
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: useClaudeMdList });
    await act(() => Promise.resolve());
    // 検証
    expect([requested, result.current.files]).toEqual([[], []]);
  });
});

describe("useTargetNames", () => {
  // 一覧から名前と、開けるかを求める（正常系）
  test.each([
    { target: "claude-md:/a/b/CLAUDE.md", expected: ["CLAUDE.md", "b", true] },
    { target: "claude-md:/x/CLAUDE.md", expected: ["CLAUDE.md", null, false] },
    { target: "D-1", expected: ["D-1", null, true] },
  ])("use_target_names ($target)", async ({ target, expected }) => {
    // 準備
    server.use(...claudeMdHandlers({ files: FILES }));
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ names: useTargetNames(), loaded: useClaudeMdList().loaded }) });
    // 実行
    await waitFor(() => { expect(result.current.loaded).toBe(true); });
    const { nameOf, folderOf, canOpen } = result.current.names;
    // 検証
    expect([nameOf(target), folderOf(target), canOpen(target)]).toEqual(expected);
  });
});
