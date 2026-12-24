import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { DetailFullscreen } from "@/features/detail/detail-fullscreen/detail-fullscreen";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter, renderRoute } from "@/testing/render";

import classes from "./detail-fullscreen.module.css";

describe("DetailFullscreen", () => {
  // モーダルで開く（正常系）
  test("detail_fullscreen", async () => {
    // 実行
    renderRoute("/?tab=decisions&id=D-1&full=1");
    // 検証
    expect(await screen.findByRole("dialog", { name: /D-1の題/ })).toBeInTheDocument();
  });
  // 窓の 9/10 の大きさで開く（正常系）
  test("detail_fullscreen_size", async () => {
    // 実行
    renderRoute("/?tab=decisions&id=D-1&full=1");
    const dialog = await screen.findByRole("dialog", { name: /D-1の題/ });
    // 検証
    expect(dialog.closest(".mantine-Modal-root")?.getAttribute("style") ?? "").toContain("--modal-size: 90%");
    expect(dialog).toHaveClass(classes.content);
  });
  // 下端にコメント（正常系）
  test("detail_fullscreen_when_comments", async () => {
    // 実行
    renderRoute("/?tab=decisions&id=D-1&full=1");
    const dialog = await screen.findByRole("dialog", { name: /D-1の題/ });
    // 検証
    expect(await within(dialog).findByRole("textbox", { name: /D-1 へのコメント/ })).toBeInTheDocument();
  });

  // 選んでいるタブで開き、見出しのボタンでタブを選ぶ（正常系）
  test("detail_fullscreen_when_tab", async () => {
    // 準備
    const decisions = [{ id: "D-1", title: "D-1の題", status: "未決定", related: [{ to: "D-2", type: "see_also" }] }, { id: "D-2", title: "D-2の題", status: "未決定" }];
    stubRecords({ decisions });
    const onSelectTab = vi.fn();
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-1&full=1", ui: <DetailFullscreen id="D-1" index={buildIndex({ ...RECORDS, decisions } as unknown as MindmapData)} selection={{ id: "D-1", tab: "related" }} onSelectTab={onSelectTab} /> });
    const dialog = await screen.findByRole("dialog", { name: /D-1の題/ });
    const group = within(dialog).getByRole("group", { name: "詳細の表示" });
    // 検証
    expect(within(group).getByRole("button", { name: "関連" })).toHaveAttribute("aria-pressed", "true");
    expect(within(dialog).getByRole("heading", { name: "関連する項目" })).toBeInTheDocument();
    // 実行
    await userEvent.click(within(group).getByRole("button", { name: /^コメント/ }));
    // 検証
    expect(onSelectTab).toHaveBeenCalledWith({ id: "D-1", tab: "comments" });
  });

  // 全画面でも案を選んで溜める（正常系）
  test("detail_fullscreen_when_choose_option", async () => {
    // 準備
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let items: unknown[] = [];
    server.use(
      http.get("*/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.post("*/api/comments", async ({ request }) => {
        const body = (await request.json()) as { target: string; choice: { key: string } };
        bodies.push(body);
        items = [{ id: "C-1", target: body.target, loc: null, thread: null, body: null, choice: body.choice, created: "2026-11-04T02:21:00+00:00" }];
        return HttpResponse.json({ id: "C-1", created: "2026-11-04T02:21:00+00:00", count: 1 }, { status: 201 });
      }),
    );
    stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", options: [{ key: "A", content: "案 A" }, { key: "B", content: "案 B" }] }] });
    renderRoute("/?tab=decisions&id=D-1&full=1");
    const dialog = await screen.findByRole("dialog", { name: /D-1の題/ });
    // 実行
    await user.click(await within(dialog).findByRole("button", { name: "案 B を選ぶ" }));
    // 検証
    await waitFor(() => { expect(bodies).toEqual([{ target: "D-1", choice: { key: "B" } }]); });
    const toggle = await within(dialog).findByRole("button", { name: "案 B を選んでいます（未送信）" });
    expect(toggle.closest("[data-chosen]")).not.toHaveAttribute("data-sent");
  });

  // 閉じると詳細パネルの全画面表示のボタンへフォーカスを移す（正常系）
  test.each([
    { name: "button", url: "/?tab=decisions&id=D-1", opens: true },
    { name: "url", url: "/?tab=decisions&id=D-1&full=1", opens: false },
  ])("detail_fullscreen_when_closed ($name)", async ({ url, opens }) => {
    // 準備
    renderRoute(url);
    if (opens) await userEvent.click(await screen.findByRole("button", { name: "全画面表示" }));
    const dialog = await screen.findByRole("dialog", { name: /D-1の題/ });
    await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement));
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await waitFor(() => expect(within(screen.getByRole("complementary", { name: "詳細" })).getByRole("button", { name: "全画面表示" })).toHaveFocus());
  });
});
