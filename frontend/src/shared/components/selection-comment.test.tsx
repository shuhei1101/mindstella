import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { SelectionComment } from "@/shared/components/selection-comment";

const rect = (top: number): DOMRect => new DOMRect(100, top, 200, 20);
const area = { viewport: { width: 1280, height: 800 }, scroller: new DOMRect(0, 60, 1280, 740) };

describe("SelectionComment", () => {
  // 押す（正常系）
  test("selection_comment", async () => {
    // 準備
    const onOpen = vi.fn();
    render(<SelectionComment anchor={{ first: rect(300), last: rect(320) }} area={area} onOpen={onOpen} onClose={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "選んだ箇所にコメント" }));
    // 検証
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  // 上に収まらない（正常系）
  test("selection_comment_when_below", () => {
    // 準備と実行
    render(<SelectionComment anchor={{ first: rect(62), last: rect(82) }} area={area} onOpen={vi.fn()} onClose={vi.fn()} />);
    const group = screen.getByRole("group", { name: "選んだ箇所の操作" });
    // 検証
    expect(Number.parseFloat(group.style.top)).toBeGreaterThanOrEqual(82 + 20);
  });

  // 検索のボタンを並べて押す（正常系）
  test.each([
    { name: "with_search", withSearch: true, buttons: ["選んだ箇所にコメント", "選んだ文字列で検索"], press: "選んだ文字列で検索", searchCalls: 1, openCalls: 0 },
    { name: "without_search", withSearch: false, buttons: ["選んだ箇所にコメント"], press: "選んだ箇所にコメント", searchCalls: 0, openCalls: 1 },
  ])("selection_comment_when_search: $name", async ({ withSearch, buttons, press, searchCalls, openCalls }) => {
    // 準備
    const onOpen = vi.fn();
    const onSearch = vi.fn();
    render(<SelectionComment anchor={{ first: rect(300), last: rect(320) }} area={area} onOpen={onOpen} onSearch={withSearch ? onSearch : undefined} onClose={vi.fn()} />);
    const group = screen.getByRole("group", { name: "選んだ箇所の操作" });
    const shown = within(group).getAllByRole("button");
    // 実行
    await userEvent.click(within(group).getByRole("button", { name: press }));
    // 検証
    expect(shown.map((button) => button.getAttribute("aria-label"))).toEqual(buttons);
    expect(onSearch).toHaveBeenCalledTimes(searchCalls);
    expect(onOpen).toHaveBeenCalledTimes(openCalls);
  });

  // Tab で検索のボタンへ移り、Esc で閉じる（正常系）
  test("selection_comment_when_search_keyboard", async () => {
    // 準備
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(<SelectionComment anchor={{ first: rect(300), last: rect(320) }} area={area} onOpen={vi.fn()} onSearch={vi.fn()} onClose={onClose} />);
    screen.getByRole("button", { name: "選んだ箇所にコメント" }).focus();
    // 実行
    await user.tab();
    const search = screen.getByRole("button", { name: "選んだ文字列で検索" });
    const focused = document.activeElement === search;
    await user.keyboard("{Escape}");
    // 検証
    expect(focused).toBe(true);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("SelectionComment tooltips", () => {
  // ツールチップは、選んだ文字を覆わない側に出す（正常系）
  test.each([
    { name: "above", top: 300, side: "top" },
    { name: "below", top: 62, side: null },
  ])("selection_comment_when_tooltip ($name)", ({ top, side }) => {
    // 実行
    render(<SelectionComment anchor={{ first: rect(top), last: rect(top + 20) }} area={area} onOpen={vi.fn()} onSearch={vi.fn()} onClose={vi.fn()} />);
    // 検証
    const buttons = within(screen.getByRole("group", { name: "選んだ箇所の操作" })).getAllByRole("button");
    expect(buttons.map((button) => button.getAttribute("data-tooltip"))).toEqual(["選んだ箇所にコメント", "選んだ文字列で検索"]);
    for (const button of buttons) {
      expect(button).toHaveAccessibleName(button.getAttribute("data-tooltip") ?? "");
      expect(button.getAttribute("data-tooltip-side")).toBe(side);
    }
  });
});

describe("SelectionComment mark", () => {
  // 入口を検出する属性を持つ（正常系）
  test("selection_comment_entry_mark", () => {
    // 実行
    render(<SelectionComment anchor={{ first: rect(300), last: rect(320) }} area={area} onOpen={vi.fn()} onClose={vi.fn()} />);
    // 検証
    expect(screen.getByRole("group", { name: "選んだ箇所の操作" })).toHaveAttribute("data-selection-entry");
  });
});
