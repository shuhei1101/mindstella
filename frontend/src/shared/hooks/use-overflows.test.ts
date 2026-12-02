import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { useOverflows, type OverflowAxis } from "@/shared/hooks/use-overflows";

/** 大きさを差し替えた要素 */
const boxOf = (size: { scrollWidth?: number; clientWidth?: number; scrollHeight?: number; clientHeight?: number }): HTMLElement => {
  const element = document.createElement("div");
  for (const [name, value] of Object.entries(size)) Object.defineProperty(element, name, { configurable: true, get: () => value });
  return element;
};

/** 張った ResizeObserver を発火させる */
const stubResizeObserver = () => {
  const callbacks: (() => void)[] = [];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        callbacks.push(callback);
      }
      observe(): void {}
      disconnect(): void {}
    },
  );
  vi.stubGlobal("requestAnimationFrame", (callback: () => void) => {
    callback();
    return 1;
  });
  vi.stubGlobal("cancelAnimationFrame", () => {});
  return { fire: () => callbacks.at(-1)?.(), count: () => callbacks.length };
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useOverflows", () => {
  // 向きごとに超えたかを返却する（正常系）
  test.each([
    ["inline", { scrollWidth: 401, clientWidth: 400 }, false],
    ["inline", { scrollWidth: 402, clientWidth: 400 }, true],
    ["block", { scrollHeight: 60, clientHeight: 20 }, true],
  ] as const)("use_overflows (%s %o)", (axis: OverflowAxis, size, expected) => {
    // 準備
    stubResizeObserver();
    const box = { current: boxOf(size) };
    // 実行
    const { result } = renderHook(() => useOverflows({ box, axis, open: false }));
    // 検証
    expect(result.current).toBe(expected);
  });

  // 大きさが変わったら測り直し、開いている間は前の値を保つ（正常系）
  test("use_overflows_when_resized", () => {
    // 準備
    const observer = stubResizeObserver();
    let scrollHeight = 20;
    const element = document.createElement("div");
    Object.defineProperty(element, "scrollHeight", { configurable: true, get: () => scrollHeight });
    Object.defineProperty(element, "clientHeight", { configurable: true, get: () => 20 });
    const box = { current: element };
    const { result, rerender } = renderHook(({ open }) => useOverflows({ box, axis: "block", open }), { initialProps: { open: false } });
    const before = result.current;
    // 実行: 全文が伸びる
    scrollHeight = 60;
    act(() => observer.fire());
    const afterResize = result.current;
    // 実行: 開いて全文が縮む
    const observers = observer.count();
    scrollHeight = 20;
    rerender({ open: true });
    // 検証
    expect([before, afterResize]).toEqual([false, true]);
    expect(result.current).toBe(true);
    expect(observer.count()).toBe(observers);
  });
});
