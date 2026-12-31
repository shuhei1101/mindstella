// 単体テストの共通の準備: jest-dom の matcher・MSW のサーバー・端末の保存領域の後始末
import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react/pure";
import { createElement, type ComponentType, type ReactNode } from "react";
import { afterAll, afterEach, beforeAll, vi } from "vitest";

import { server } from "@/testing/msw/server";
import { TestProviders } from "@/testing/test-providers";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

// Testing Library の render・renderHook が描く部品を、テストが指定した wrapper の外側から MantineProvider で包む
vi.mock("@testing-library/react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@testing-library/react")>();
  const withProviders = (Inner: ComponentType<{ children: ReactNode }> | undefined) => {
    const Wrapper = ({ children }: { children: ReactNode }) =>
      createElement(TestProviders, null, Inner === undefined ? children : createElement(Inner, null, children));
    return Wrapper;
  };
  return {
    ...actual,
    render: ((ui: Parameters<typeof actual.render>[0], options?: Parameters<typeof actual.render>[1]) => actual.render(ui, { ...options, wrapper: withProviders(options?.wrapper) })) as typeof actual.render,
    renderHook: ((callback: Parameters<typeof actual.renderHook>[0], options?: Parameters<typeof actual.renderHook>[1]) => actual.renderHook(callback, { ...options, wrapper: withProviders(options?.wrapper) })) as typeof actual.renderHook,
  };
});

// Testing Library の waitFor・findBy の待ちの上限
configure({ asyncUtilTimeout: WAIT_TIMEOUT_MS });

// jsdom は ResizeObserver を持たないため、大きさを通知しない空の実装を配置する
class NoopResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
const environment: { ResizeObserver?: typeof ResizeObserver } = globalThis;
environment.ResizeObserver ??= NoopResizeObserver;

// `// @vitest-environment node` のテスト（DOM を使用しない）では、DOM の空の実装を配置しない
const hasDom = typeof window !== "undefined";

if (hasDom) {
  // jsdom は window.scrollTo を持たないため、ルーターのスクロール位置の復元が呼ぶ空の実装を配置する
  window.scrollTo = () => undefined;

  // jsdom は popover の API と document.fonts を持たないため、ツールチップが呼ぶ空の実装を配置する
  for (const name of ["showPopover", "hidePopover"] as const) {
    if (!(name in HTMLElement.prototype)) Object.defineProperty(HTMLElement.prototype, name, { value: () => undefined, configurable: true, writable: true });
  }
  if (!("fonts" in document)) Object.defineProperty(document, "fonts", { value: Object.assign(new Set(), { ready: Promise.resolve() }), configurable: true });

  // jsdom は matchMedia を持たないため、Mantine の配色の判定が呼ぶ、どの条件にも該当しない実装を配置する
  if (typeof window.matchMedia !== "function") {
    window.matchMedia = (query: string): MediaQueryList => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }) as unknown as MediaQueryList;
  }
}

beforeAll(() => {
  // handler の無い要求はテストを失敗させる
  server.listen({ onUnhandledFrame: "error" });
});

// 偽の時計を使用したテストの後でも待てるように、差し替える前の setTimeout を使用する
const realSetTimeout = globalThis.setTimeout;

afterEach(async () => {
  server.resetHandlers();
  if (!hasDom) return;
  // DOM を持つテストだけ端末の保存領域を空にする
  localStorage.clear();
  // 描いた部品を片付け、片付けの次のタスクで動くフォーカスの移動を、次のテストへ持ち越さずに終わらせる
  cleanup();
  await new Promise((resolve) => { realSetTimeout(resolve, 0); });
});

afterAll(() => {
  server.close();
});
