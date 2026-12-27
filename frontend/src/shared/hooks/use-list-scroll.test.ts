import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useListScroll } from "@/shared/hooks/use-list-scroll";

beforeEach(() => {
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 0;
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

/** スクロールできる要素を作り、ref に引き渡す */
const attach = (ref: (element: HTMLElement | null) => void): HTMLElement => {
  const element = document.createElement("div");
  Object.defineProperty(element, "scrollHeight", { value: 2000 });
  Object.defineProperty(element, "clientHeight", { value: 300 });
  ref(element);
  return element;
};

describe("useListScroll", () => {
  // 離れる前の位置へ戻す（正常系）
  test("use_list_scroll", () => {
    // 準備
    const first = renderHook(() => useListScroll({ key: "tasks:board", pages: {}, ready: true }));
    const before = attach(first.result.current);
    before.scrollTop = 400;
    before.dispatchEvent(new Event("scroll"));
    first.unmount();
    // 実行
    const second = renderHook(({ ready }) => useListScroll({ key: "tasks:board", pages: {}, ready }), { initialProps: { ready: false } });
    const after = attach(second.result.current);
    second.rerender({ ready: true });
    // 検証
    expect(after.scrollTop).toBe(400);
  });

  // 再描画では位置を変えない（正常系）
  test("use_list_scroll_when_rerendered", () => {
    // 準備
    sessionStorage.setItem("mindmap-list-scroll", JSON.stringify({ "tasks:board": { top: 400, left: 0 } }));
    const view = renderHook(() => useListScroll({ key: "tasks:board", pages: {}, ready: true }));
    const element = attach(view.result.current);
    element.scrollTop = 120;
    element.dispatchEvent(new Event("scroll"));
    // 実行
    view.rerender();
    // 検証
    expect(element.scrollTop).toBe(120);
  });

  // 残したページと異なるページでは戻さない（正常系）
  test.each([
    { name: "same", pages: { page: 2 }, expected: 400 },
    { name: "first", pages: {}, expected: 0 },
  ])("use_list_scroll_when_page_differs ($name)", ({ pages, expected }) => {
    // 準備
    const first = renderHook(() => useListScroll({ key: "docs:table", pages: { page: 2 }, ready: true }));
    const before = attach(first.result.current);
    before.scrollTop = 400;
    before.dispatchEvent(new Event("scroll"));
    first.unmount();
    // 実行
    const second = renderHook(() => useListScroll({ key: "docs:table", pages, ready: true }));
    const after = attach(second.result.current);
    // 検証
    expect(after.scrollTop).toBe(expected);
  });

  // 画面と表示形式ごとの識別子を付ける（正常系）
  test("use_list_scroll_when_scroll_id", () => {
    // 準備
    const view = renderHook(({ key }) => useListScroll({ key, pages: {}, ready: true }), { initialProps: { key: "tasks:board" } });
    const board = attach(view.result.current);
    // 実行
    view.rerender({ key: "tasks:table" });
    const table = attach(view.result.current);
    // 検証
    expect(board).toHaveAttribute("data-scroll-restoration-id", "list:tasks:board");
    expect(table).toHaveAttribute("data-scroll-restoration-id", "list:tasks:table");
  });
});
