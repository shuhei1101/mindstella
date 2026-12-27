import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { DiffMinimap } from "@/shared/components/diff-minimap";

/** 通知を手で発生させる ResizeObserver。作った全ての監視の関数を持つ */
const resizeCallbacks: (() => void)[] = [];
class ManualResizeObserver {
  constructor(callback: () => void) {
    resizeCallbacks.push(callback);
  }
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

/** 作った全ての ResizeObserver に大きさの変化を通知する */
const notifyResize = (): void => {
  resizeCallbacks.forEach((callback) => {
    callback();
  });
};

/** jsdom は scrollTop を保持しないため、代入した値を読み返せるようにする */
const holdScrollTop = (element: HTMLElement): void => {
  let top = 0;
  Object.defineProperty(element, "scrollTop", {
    configurable: true,
    get: () => top,
    set: (value: number) => {
      top = value;
    },
  });
};

/** 本文の描き始め（requestAnimationFrame）を待つ */
const nextFrame = (): Promise<void> => act(() => new Promise<void>((resolve) => requestAnimationFrame(() => { resolve(); })));

afterEach(() => {
  resizeCallbacks.length = 0;
  vi.unstubAllGlobals();
});

describe("DiffMinimap", () => {
  // マーカーが無い（正常系）
  test("diff_minimap_when_no_marks", () => {
    // 実行
    render(<DiffMinimap shown><p>本文</p></DiffMinimap>);
    // 検証
    expect(screen.getByText("本文")).toBeInTheDocument();
    expect(screen.queryByRole("toolbar", { name: "変わった箇所" })).not.toBeInTheDocument();
  });

  // 入力を伴わないスクロールの後は、本文が伸びても位置を戻さない（正常系）
  test("diff_minimap_when_scrolled_after_render", async () => {
    // 準備
    vi.stubGlobal("ResizeObserver", ManualResizeObserver);
    const onBodyScroll = vi.fn();
    render(<DiffMinimap shown={false} initialScrollTop={0} onBodyScroll={onBodyScroll}><p>本文</p></DiffMinimap>);
    const region = screen.getByRole("region", { name: "詳細の本文" });
    holdScrollTop(region);
    await nextFrame();
    // 実行
    region.scrollTop = 500;
    fireEvent.scroll(region);
    await act(async () => {
      region.append(document.createElement("p"));
      await Promise.resolve();
    });
    notifyResize();
    // 検証
    expect(region.scrollTop).toBe(500);
    expect(onBodyScroll).toHaveBeenCalledWith(500);
  });

  // 利用者が動かすまでは、本文が伸びるたびに位置を戻す（正常系）
  test("diff_minimap_when_restoring", async () => {
    // 準備
    vi.stubGlobal("ResizeObserver", ManualResizeObserver);
    const onBodyScroll = vi.fn();
    render(<DiffMinimap shown={false} initialScrollTop={300} onBodyScroll={onBodyScroll}><p>本文</p></DiffMinimap>);
    const region = screen.getByRole("region", { name: "詳細の本文" });
    holdScrollTop(region);
    await nextFrame();
    // 実行（戻した代入で発生する scroll）
    fireEvent.scroll(region);
    await act(async () => {
      region.append(document.createElement("p"));
      await Promise.resolve();
    });
    region.scrollTop = 0;
    notifyResize();
    // 検証
    expect(region.scrollTop).toBe(300);
    expect(onBodyScroll).not.toHaveBeenCalled();
  });
});

describe("DiffMinimap scroll id", () => {
  // 受け取った識別子を本文のスクロール領域に付ける（正常系）
  test.each([
    { name: "given", props: { scrollId: "detail:A-1:main" }, expected: "detail:A-1:main" },
    { name: "omitted", props: {}, expected: null },
  ])("diff_minimap_when_scroll_id ($name)", ({ props, expected }) => {
    // 実行
    render(<DiffMinimap shown={false} {...props}><p>本文</p></DiffMinimap>);
    // 検証
    expect(screen.getByRole("region", { name: "詳細の本文" }).getAttribute("data-scroll-restoration-id")).toBe(expected);
  });
});

describe("DiffMinimap selection scope", () => {
  // 入口を閉じた後にフォーカスを受ける領域を示す（正常系）
  test("diff_minimap_selection_scope", () => {
    // 準備
    render(<DiffMinimap shown={false}><p>本文</p></DiffMinimap>);
    const region = screen.getByRole("region", { name: "詳細の本文" });
    // 実行
    region.focus();
    // 検証
    expect(region).toHaveAttribute("data-selection-scope");
    expect(region).toHaveFocus();
  });
});
