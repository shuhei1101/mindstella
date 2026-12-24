import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ItemAddPanel } from "@/features/detail/detail-panel/components/item-add-panel";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";

const open = (props: { overlapsLeft?: boolean; raised?: boolean; inert?: boolean } = {}) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ItemAddPanel kind="tasks" target={null} index={buildIndex(RECORDS as unknown as MindmapData)} edits={[]} {...props} />
    </QueryClientProvider>,
  );

describe("ItemAddPanel", () => {
  // タイトルを離れたときに溜める（正常系）
  test("item_add_panel", async () => {
    // 準備
    const posted = vi.fn<(body: unknown) => Response>(() => HttpResponse.json({ id: "E-1", target: "new-1", count: 1 }, { status: 201 }));
    server.use(http.post("/api/edits", async ({ request }) => posted(await request.json())));
    open();
    const title = screen.getByRole("textbox", { name: "タイトル" });
    // 実行
    await userEvent.type(title, "足す");
    await userEvent.tab();
    // 検証
    await waitFor(() => { expect(posted).toHaveBeenCalledWith({ op: "item-add", key: "tasks", value: { status: "未着手", task_type: "作業", title: "足す" } }); });
  });

  // 空のタイトル（異常系）
  test("item_add_panel_when_title_empty", async () => {
    // 準備
    const posted = vi.fn(() => HttpResponse.json({}, { status: 201 }));
    server.use(http.post("/api/edits", posted));
    open();
    // 実行
    await userEvent.type(screen.getByRole("textbox", { name: "タイトル" }), "  ");
    await userEvent.tab();
    // 検証
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(posted).not.toHaveBeenCalled();
  });
});

describe("ItemAddPanel close and layer", () => {
  afterEach(() => {
    usePanelFrontStore.setState({ front: "left" });
  });

  // 閉じるボタンのツールチップ（正常系）
  test("item_add_panel_when_close_title", () => {
    // 実行
    open();
    // 検証
    expect(screen.getByRole("button", { name: "追加の入力を閉じる" })).toHaveAttribute("data-tooltip", "閉じる（Esc）");
    expect(screen.getByRole("button", { name: "追加の入力を閉じる" })).toHaveAttribute("aria-keyshortcuts", "Escape");
  });

  // 左のパネルと重なる間は、最後に操作した側を前に出す（正常系）
  test("item_add_panel_front_when_operated", () => {
    // 準備
    open({ overlapsLeft: true });
    const panel = screen.getByRole("complementary", { name: "タスクを追加" });
    // 検証（描いた直後）
    expect(panel).toHaveAttribute("data-layer", "front");
    // 実行（左のパネルを前に出す）
    act(() => { usePanelFrontStore.getState().bringToFront("left"); });
    // 検証
    expect(panel).toHaveAttribute("data-layer", "back");
    // 実行（中を押す）
    fireEvent.pointerDown(screen.getByRole("textbox", { name: "タイトル" }));
    // 検証
    expect(panel).toHaveAttribute("data-layer", "front");
  });

  // グレーアウトの下になる間は、重なり順を持たない（正常系）
  test("item_add_panel_front_when_operated (behind)", () => {
    // 実行
    open();
    // 検証
    expect(screen.getByRole("complementary", { name: "タスクを追加" })).not.toHaveAttribute("data-layer");
  });

  // 左のパネルより前に出すことを示す属性を付ける（正常系）
  test.each([{ raised: true }, { raised: false }])("item_add_panel_when_raised ($raised)", ({ raised }) => {
    // 実行
    open({ raised });
    // 検証
    expect(screen.getByRole("complementary", { name: "タスクを追加" }).hasAttribute("data-raised")).toBe(raised);
  });

  // 後ろの画面の間は操作できない（正常系）
  test.each([true, false])("item_add_panel_when_inert (%s)", (inert) => {
    // 実行
    open({ inert });
    // 検証
    expect(screen.getByRole("complementary", { name: "タスクを追加" }).hasAttribute("inert")).toBe(inert);
  });
});
