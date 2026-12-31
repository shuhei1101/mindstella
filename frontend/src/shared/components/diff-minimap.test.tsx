import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, onTestFinished, test, vi } from "vitest";

import { DiffMinimap } from "@/shared/components/diff-minimap";
import { watchFonts } from "@/shared/core/font-load";

vi.mock("@/shared/core/font-load", () => ({ watchFonts: vi.fn(() => () => undefined) }));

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

describe("DiffMinimap fonts", () => {
  // 書体の適用で本文の高さが変わったら、マーカーの位置を計算し直す（正常系）
  test("diff_minimap_when_fonts_applied", async () => {
    // 準備
    let top = 100;
    vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      return (this.matches(".df-kv") ? { top, bottom: top + 20, height: 20 } : { top: 0, bottom: 400, height: 400 }) as DOMRect;
    });
    vi.spyOn(Element.prototype, "scrollHeight", "get").mockReturnValue(1000);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(400);
    onTestFinished(() => { vi.restoreAllMocks(); });
    vi.mocked(watchFonts).mockClear();
    const { container } = render(<DiffMinimap shown><div className="df-kv">値</div></DiffMinimap>);
    await nextFrame();
    const markStyle = (): string | null | undefined => container.querySelector(".df-map-m")?.getAttribute("style");
    const before = markStyle();
    // 実行
    top = 500;
    act(() => { vi.mocked(watchFonts).mock.calls[0]?.[0](); });
    await nextFrame();
    // 検証
    expect(before).toBeTruthy();
    expect(markStyle()).toBeTruthy();
    expect(markStyle()).not.toBe(before);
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
