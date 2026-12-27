import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { TabOrderList } from "@/features/settings/display-settings/components/tab-order-list";
import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { KIND_KEYS } from "@/shared/core/kinds";
import { DEFAULT_TAB_ORDER, type MovableTab, moveTab } from "@/shared/core/tab-order";

const LOGS_FIRST = moveTab({ order: DEFAULT_TAB_ORDER, tab: "logs", to: 0 });
const ROW_HEIGHT = 40;

const rows = (): (string | null)[] => [...document.querySelectorAll("[data-tab-row]")].map((row) => row.getAttribute("data-tab-row"));
const handleOf = (label: string): HTMLElement => screen.getByRole("button", { name: `${label}の並び順を変更` });

/** 一覧を描き、通知を受ける関数を返却する */
const renderList = (order: readonly MovableTab[] = DEFAULT_TAB_ORDER) => {
  const onToggleKind = vi.fn();
  const onOrderChange = vi.fn();
  const onKeyDown = vi.fn();
  render(
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions -- 一覧の外へ届く keydown を記録する
    <div onKeyDown={onKeyDown}>
      <TabOrderList order={order} visibleKinds={KIND_KEYS} counts={{}} onToggleKind={onToggleKind} onOrderChange={onOrderChange} />
    </div>,
  );
  return { onToggleKind, onOrderChange, onKeyDown };
};

/** 行の位置を、今の並び順に上から 40px ずつにする */
const stubRowRects = (): void => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    const at = this.parentElement === null ? 0 : [...this.parentElement.children].indexOf(this);
    return new DOMRect(0, at * ROW_HEIGHT, 300, ROW_HEIGHT);
  });
};

/** 会話ログの行を先頭までドラッグする（離さない） */
const dragLogsToFirst = (): void => {
  fireEvent.pointerDown(handleOf("会話ログ"), { pointerId: 1, button: 0, clientX: 280, clientY: 8.5 * ROW_HEIGHT });
  fireEvent.pointerMove(document, { pointerId: 1, clientX: 280, clientY: ROW_HEIGHT / 2 });
};

afterEach(() => {
  document.querySelector("#mindmap-data")?.remove();
  resetEmbeddedDataForTest();
  vi.restoreAllMocks();
});

describe("TabOrderList tooltips", () => {
  // つまみは、上に出す共通のツールチップを持つ（正常系）
  test("tab_order_list_when_tooltip", () => {
    // 実行
    renderList();
    // 検証
    const handles = screen.getAllByRole("button", { name: /の並び順を変更$/ });
    expect(handles).toHaveLength(DEFAULT_TAB_ORDER.length);
    for (const handle of handles) {
      expect(handle).toHaveAttribute("data-tooltip", "ドラッグか ↑・↓ キーで並べ替え");
      expect(handle).toHaveAttribute("data-tooltip-side", "top");
    }
  });
});

describe("TabOrderList", () => {
  // 指定した順に行を並べ、「外部」「CLAUDE.md」の行はチェックを持たない（正常系）
  test("tab_order_list", async () => {
    // 準備
    const { onToggleKind } = renderList(LOGS_FIRST);
    // 実行
    await userEvent.click(screen.getByRole("checkbox", { name: /タスク/ }));
    // 検証
    const rowOf = (tab: string): Element | null => document.querySelector(`[data-tab-row="${tab}"]`);
    expect(rows()).toEqual(LOGS_FIRST);
    expect([rowOf("external"), rowOf("claude-md")].map((row) => row?.querySelector("input"))).toEqual([null, null]);
    expect(rowOf("external")).toHaveTextContent("資料と一緒に表示");
    expect(rowOf("claude-md")).toHaveTextContent("常に表示");
    expect(onToggleKind).toHaveBeenCalledExactlyOnceWith("tasks");
  });

  // つまみのキーで移し、読み上げる（正常系）
  test.each([
    { label: "資料", key: "{ArrowUp}", expected: moveTab({ order: DEFAULT_TAB_ORDER, tab: "docs", to: 0 }), status: "資料を 9 件中 1 番目に移動しました" },
    { label: "検討事項", key: "{ArrowDown}", expected: moveTab({ order: DEFAULT_TAB_ORDER, tab: "decisions", to: 1 }), status: "検討事項を 9 件中 2 番目に移動しました" },
    { label: "会話ログ", key: "{Home}", expected: LOGS_FIRST, status: "会話ログを 9 件中 1 番目に移動しました" },
    { label: "検討事項", key: "{End}", expected: moveTab({ order: DEFAULT_TAB_ORDER, tab: "decisions", to: 8 }), status: "検討事項を 9 件中 9 番目に移動しました" },
  ])("tab_order_list_when_key ($label $key)", async ({ label, key, expected, status }) => {
    // 準備
    const { onOrderChange } = renderList();
    handleOf(label).focus();
    // 実行
    await userEvent.keyboard(key);
    // 検証
    expect(onOrderChange).toHaveBeenCalledExactlyOnceWith(expected);
    expect(screen.getByRole("status")).toHaveTextContent(status);
  });

  // 配る書き出しでは「CLAUDE.md」の行を出さず、並びの中の位置は保つ（正常系）
  test("tab_order_list_when_embedded", async () => {
    // 準備
    const element = document.createElement("script");
    element.type = "application/json";
    element.id = "mindmap-data";
    element.textContent = '{"settings":{}}';
    document.body.append(element);
    const { onOrderChange } = renderList();
    handleOf("会話ログ").focus();
    // 実行
    await userEvent.keyboard("{Home}");
    // 検証
    expect(rows()).toEqual(DEFAULT_TAB_ORDER.filter((tab) => tab !== "claude-md"));
    expect(screen.getByRole("status")).toHaveTextContent("会話ログを 8 件中 1 番目に移動しました");
    expect(onOrderChange).toHaveBeenCalledExactlyOnceWith(LOGS_FIRST);
  });

  // 端の行と、並べ替え以外のキーでは変えない（正常系）
  test.each([
    { label: "検討事項", key: "{ArrowUp}" },
    { label: "会話ログ", key: "{ArrowDown}" },
    { label: "資料", key: "a" },
  ])("tab_order_list_when_key_ignored ($label $key)", async ({ label, key }) => {
    // 準備
    const { onOrderChange } = renderList();
    handleOf(label).focus();
    // 実行
    await userEvent.keyboard(key);
    // 検証
    expect(onOrderChange).not.toHaveBeenCalled();
  });

  // 離したときに確定する（正常系）
  test("tab_order_list_when_dragged", () => {
    // 準備
    const { onOrderChange } = renderList();
    stubRowRects();
    // 実行（先頭まで動かす）
    dragLogsToFirst();
    // 検証
    expect(rows()).toEqual(LOGS_FIRST);
    expect(onOrderChange).not.toHaveBeenCalled();
    // 実行（離す）
    fireEvent.pointerUp(document, { pointerId: 1, clientX: 280, clientY: ROW_HEIGHT / 2 });
    // 検証
    expect(onOrderChange).toHaveBeenCalledExactlyOnceWith(LOGS_FIRST);
  });

  // 取り消すと元の並びに戻す（正常系）
  test.each([
    { name: "pointercancel", cancel: (): void => { fireEvent.pointerCancel(document, { pointerId: 1 }); } },
    {
      name: "escape",
      cancel: (): void => {
        fireEvent.keyDown(handleOf("会話ログ"), { key: "Escape" });
        fireEvent.pointerUp(document, { pointerId: 1, clientX: 280, clientY: ROW_HEIGHT / 2 });
      },
    },
  ])("tab_order_list_when_drag_canceled ($name)", ({ cancel }) => {
    // 準備
    const { onOrderChange, onKeyDown } = renderList();
    stubRowRects();
    dragLogsToFirst();
    // 実行
    cancel();
    // 検証
    expect(rows()).toEqual(DEFAULT_TAB_ORDER);
    expect(onOrderChange).not.toHaveBeenCalled();
    expect(onKeyDown).not.toHaveBeenCalled();
  });
});
