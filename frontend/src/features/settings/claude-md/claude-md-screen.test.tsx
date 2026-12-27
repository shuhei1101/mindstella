import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ClaudeMdScreen } from "@/features/settings/claude-md/claude-md-screen";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { readListScroll } from "@/shared/stores/screen-state-store";
import { claudeMdFileOf, claudeMdHandlers } from "@/testing/msw/claude-md";
import { stubEdits } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter } from "@/testing/render";

const FILES = [
  claudeMdFileOf({ id: "0a1b2c3d4e5f", scope: "user", path: "/home/u/.claude/CLAUDE.md" }),
  claudeMdFileOf({ id: "3f9a1c0b7e42", scope: "ancestor", path: "/w/CLAUDE.md" }),
  claudeMdFileOf({ id: "workspace", scope: "workspace", path: "/w/ws/CLAUDE.md" }),
  claudeMdFileOf({ id: "local", scope: "workspace", path: "/w/ws/CLAUDE.local.md" }),
];

const EDIT = { id: "E-1", target: "claude-md:/w/CLAUDE.md", op: "set", key: "body", value: "本文", before: null, base: null, created: "2026-12-28T00:00:00+00:00" };

const ANCESTOR_ROW = { name: /^\/w\/CLAUDE\.md/ };

afterEach(() => {
  useEditSessionStore.setState({ blocked: [] });
  sessionStorage.clear();
});

describe("ClaudeMdScreen", () => {
  // 適用範囲ごとに行を並べ、押すと開く（正常系）
  test("claude_md_screen", async () => {
    // 準備
    server.use(...claudeMdHandlers({ files: FILES }));
    const onOpen = vi.fn();
    await renderInPreviewRouter({ path: "/?tab=claude-md", ui: <ClaudeMdScreen selectedId={null} onOpen={onOpen} /> });
    // 実行
    await userEvent.click(await screen.findByRole("button", ANCESTOR_ROW));
    // 検証
    expect(screen.getAllByRole("region").map((section) => within(section).getByRole("heading").textContent)).toEqual(["ワークスペース", "上のフォルダ", "ユーザー"]);
    expect(onOpen.mock.calls).toEqual([["3f9a1c0b7e42"]]);
  });

  // 保存待ちの編集を持つ行にマーカーを付ける（正常系）
  test.each([
    { name: "pending", blocked: [], mark: "pending" },
    { name: "blocked", blocked: [{ id: "E-1", reason: "changed" as const, detail: "書き換わっています", refs: [] }], mark: "blocked" },
  ])("claude_md_screen_when_pending ($name)", async ({ blocked, mark }) => {
    // 準備
    server.use(...claudeMdHandlers({ files: FILES }));
    stubEdits([EDIT]);
    useEditSessionStore.setState({ blocked });
    // 実行
    const { container } = await renderInPreviewRouter({ path: "/?tab=claude-md", ui: <ClaudeMdScreen selectedId={null} onOpen={vi.fn()} /> });
    // 検証
    await waitFor(() => { expect(container.querySelectorAll("[data-kind]")).toHaveLength(1); });
    expect(screen.getByRole("button", ANCESTOR_ROW).querySelector<HTMLElement>("[data-kind]")?.dataset["kind"]).toBe(mark);
  });

  // 読み込めなければ再試行できる（異常系）
  test("claude_md_screen_when_failed", async () => {
    // 準備
    let calls = 0;
    server.use(
      http.get("*/api/claude-md", () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })
          : HttpResponse.json({ files: FILES });
      }),
    );
    await renderInPreviewRouter({ path: "/?tab=claude-md", ui: <ClaudeMdScreen selectedId={null} onOpen={vi.fn()} /> });
    expect(await screen.findByRole("alert")).toHaveTextContent("CLAUDE.md の一覧を読み込めませんでした。");
    const retry = screen.getByRole("button", { name: "再試行" });
    // 実行
    expect(retry.dataset["focus"]).toBe("claude-md-retry");
    await userEvent.click(retry);
    // 検証
    expect(await screen.findByRole("button", ANCESTOR_ROW)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  /** 画面を開閉する */
  const Host = () => {
    const [shown, setShown] = useState(true);
    return (
      <>
        <button type="button" onClick={() => { setShown(!shown); }}>切り替える</button>
        {shown ? <ClaudeMdScreen selectedId={null} onOpen={vi.fn()} /> : null}
      </>
    );
  };

  // 別のタブから戻るとスクロール位置を戻す（正常系）
  test("claude_md_screen_when_scroll", async () => {
    // 準備
    server.use(...claudeMdHandlers({ files: FILES }));
    await renderInPreviewRouter({ path: "/?tab=claude-md", ui: <Host /> });
    const scroller = async (): Promise<HTMLElement> => (await screen.findByRole("region", { name: "ワークスペース" })).parentElement as HTMLElement;
    const before = await scroller();
    before.scrollTop = 120;
    fireEvent.scroll(before);
    await waitFor(() => { expect(readListScroll({ key: "claude-md", pages: {} })?.top).toBe(120); });
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "切り替える" }));
    await userEvent.click(screen.getByRole("button", { name: "切り替える" }));
    // 検証
    const after = await scroller();
    expect(after).not.toBe(before);
    await waitFor(() => { expect(after.scrollTop).toBe(120); });
  });
});
