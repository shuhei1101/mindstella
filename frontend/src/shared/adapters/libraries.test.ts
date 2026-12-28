import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  getLibrary,
  LIBRARIES,
  libraryState,
  loadLibrary,
  mdmarkMapConfig,
  mdmarkMediaConfig,
  mdmarkUrls,
  resetLibrariesForTest,
  setMdmarkImportForTest,
  setMdmarkSettings,
  syntaxUrl,
  useLibraryWait,
} from "@/shared/adapters/libraries";
import { setWaitLimits } from "@/shared/core/wait-limits";

const MDMARK_CDN = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark";

const fireOn = (succeed: boolean) =>
  vi.spyOn(document.head, "appendChild").mockImplementation((node) => {
    const element = node as HTMLScriptElement;
    queueMicrotask(() => element.dispatchEvent(new Event(succeed ? "load" : "error")));
    return node;
  });

/** 文書に要素を追加せず、読み込みの要求を終わらせない */
const stallAppend = () => vi.spyOn(document.head, "appendChild").mockImplementation((node) => node);

/** `import()` の読み込みを終える関数 */
type DeferredImport = { resolve: (library: unknown) => void; reject: (error: Error) => void };

/** `import()` を、テストが終える Promise に差し替える */
const deferImport = (): DeferredImport => {
  const deferred: DeferredImport = { resolve: () => undefined, reject: () => undefined };
  const promise = new Promise((resolve, reject) => {
    Object.assign(deferred, { resolve, reject });
  });
  setMdmarkImportForTest(() => promise);
  return deferred;
};

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  resetLibrariesForTest();
  vi.unstubAllGlobals();
});

describe("loadLibrary", () => {
  // 1 度だけ読み込む（正常系）
  test("load_library", async () => {
    // 準備
    // script が読み込めたときにグローバルが配置される
    const append = vi.spyOn(document.head, "appendChild").mockImplementation((node) => {
      queueMicrotask(() => {
        vi.stubGlobal("marked", {});
        node.dispatchEvent(new Event("load"));
      });
      return node;
    });
    // 実行
    await loadLibrary("marked");
    await loadLibrary("marked");
    // 検証
    expect(append).toHaveBeenCalledTimes(1);
  });

  // 読み込めない（異常系）
  test("load_library_when_failed", async () => {
    // 準備
    fireOn(false);
    // 実行・検証
    await expect(loadLibrary("marked")).resolves.toBeNull();
  });
});

describe("loadLibrary (待ちの上限)", () => {
  // 上限を過ぎたら失敗にする（異常系）
  test.each([{ name: "marked" }, { name: "mdmark" }] as const)("load_library_when_timed_out ($name)", async ({ name }) => {
    // 準備
    vi.useFakeTimers();
    stallAppend();
    deferImport();
    const result = loadLibrary(name);
    // 実行（29999ms）
    await vi.advanceTimersByTimeAsync(29_999);
    // 検証
    expect(libraryState(name)).toBe("loading");
    // 実行（30000ms）
    await vi.advanceTimersByTimeAsync(1);
    // 検証
    expect(libraryState(name)).toBe("failed");
    await expect(result).resolves.toBeNull();
  });

  // 上限を過ぎた後に届いても、失敗のまま維持する（異常系）
  test.each([
    { name: "succeeded", settle: (deferred: DeferredImport) => { deferred.resolve({ version: () => "v" }); } },
    { name: "failed", settle: (deferred: DeferredImport) => { deferred.reject(new Error("mdmark")); } },
  ])("load_library_when_late ($name)", async ({ settle }) => {
    // 準備
    vi.useFakeTimers();
    stallAppend();
    const deferred = deferImport();
    void loadLibrary("mdmark");
    await vi.advanceTimersByTimeAsync(30_000);
    // 実行
    settle(deferred);
    await vi.advanceTimersByTimeAsync(0);
    // 検証（未処理の拒否は Vitest が失敗にする）
    expect(libraryState("mdmark")).toBe("failed");
    expect(getLibrary("mdmark")).toBeNull();
  });

  // 上限の前に終えたら、上限を過ぎても失敗にしない（正常系）
  test("load_library_when_loaded_before_timeout", async () => {
    // 準備
    vi.useFakeTimers();
    stallAppend();
    const deferred = deferImport();
    void loadLibrary("mdmark");
    await vi.advanceTimersByTimeAsync(29_999);
    // 実行
    deferred.resolve({ version: () => "v" });
    await vi.advanceTimersByTimeAsync(1000);
    // 検証
    expect(libraryState("mdmark")).toBe("ready");
    expect(vi.getTimerCount()).toBe(0);
  });

  // 配る書き出しでは上限を適用しない（正常系）
  test("load_library_when_embedded_without_timeout", async () => {
    // 準備
    vi.useFakeTimers();
    const element = document.createElement("script");
    element.type = "text/plain";
    element.id = "mindmap-mdmark";
    document.body.append(element);
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:mdmark"), revokeObjectURL: vi.fn() });
    deferImport();
    void loadLibrary("mdmark");
    // 実行
    await vi.advanceTimersByTimeAsync(30_000);
    // 検証
    expect(libraryState("mdmark")).toBe("loading");
    document.body.replaceChildren();
  });
});

describe("loadLibrary (上限の変更)", () => {
  afterEach(() => { setWaitLimits(undefined); });

  // 読み込みの途中に上限が変わったら、始めた時刻から計算し直す（正常系）
  test.each([
    { name: "extended", library_sec: 90, waited: 64_999, before: "loading" },
    { name: "shortened", library_sec: 20, waited: 0, before: "failed" },
  ])("load_library_when_limit_changed ($name)", async ({ library_sec, waited, before }) => {
    // 準備
    vi.useFakeTimers();
    stallAppend();
    deferImport();
    void loadLibrary("mdmark");
    await vi.advanceTimersByTimeAsync(25_000);
    // 実行
    setWaitLimits({ library_sec });
    await vi.advanceTimersByTimeAsync(waited);
    const seen = libraryState("mdmark");
    await vi.advanceTimersByTimeAsync(1);
    // 検証
    expect([seen, libraryState("mdmark")]).toEqual([before, "failed"]);
  });
});

describe("useLibraryWait", () => {
  // 待っているライブラリの最も早い開始時刻を返却し、終えたら null にする（正常系）
  test("use_library_wait", async () => {
    // 準備
    vi.useFakeTimers();
    const append = stallAppend();
    const deferred = deferImport();
    void loadLibrary("jsdiff");
    const script = append.mock.calls[0]?.[0] as HTMLScriptElement;
    const jsdiffAt = performance.now();
    await vi.advanceTimersByTimeAsync(5000);
    const mdmarkAt = performance.now();
    // 実行
    const { result } = renderHook(() => useLibraryWait(["mdmark", "jsdiff"]));
    // 検証
    expect(result.current).toBe(jsdiffAt);
    // 実行（jsdiff を終える）
    vi.stubGlobal(LIBRARIES.jsdiff.global, {});
    await act(async () => {
      script.dispatchEvent(new Event("load"));
      await vi.advanceTimersByTimeAsync(0);
    });
    // 検証
    expect(result.current).toBe(mdmarkAt);
    // 実行（mdmark を終える）
    await act(async () => {
      deferred.resolve({});
      await vi.advanceTimersByTimeAsync(0);
    });
    // 検証
    expect(result.current).toBeNull();
  });

  // 待つライブラリが無ければ読み込まない（正常系）
  test("use_library_wait_when_empty", () => {
    // 準備
    const append = stallAppend();
    const importModule = vi.fn();
    setMdmarkImportForTest(importModule);
    // 実行
    const { result } = renderHook(() => useLibraryWait([]));
    // 検証
    expect(result.current).toBeNull();
    expect(importModule).not.toHaveBeenCalled();
    expect(append.mock.calls.filter(([node]) => node instanceof HTMLScriptElement)).toHaveLength(0);
  });
});

describe("setMdmarkSettings", () => {
  // ref から URL を決め、無ければ develop（正常系）
  test.each([
    { name: "unset", settings: undefined, given: undefined, ref: "develop", map: undefined },
    {
      name: "latest",
      settings: { version: "latest" },
      given: "0.15.0-develop.f303255",
      ref: "0.15.0-develop.f303255",
      map: undefined,
    },
    {
      name: "tag",
      settings: { version: "v0.13.0", map: { kinds: { llm: {} } } },
      given: "0.13.0",
      ref: "0.13.0",
      map: { kinds: { llm: {} } },
    },
  ])("set_mdmark_settings ($name)", ({ settings, given, ref, map }) => {
    // 実行
    setMdmarkSettings({ settings, ref: given });
    // 検証
    expect(mdmarkUrls().js).toBe(`${MDMARK_CDN}@${ref}/dist/index.js`);
    expect(mdmarkMapConfig()).toEqual(map);
  });
});

describe("loadLibrary (mdmark)", () => {
  // mdmark は設定のバージョンの URL から integrity なしで読み込む（正常系）
  test("load_library_when_mdmark", async () => {
    // 準備
    setMdmarkSettings({ settings: { version: "v0.13.0" }, ref: "0.13.0" });
    const append = vi.spyOn(document.head, "appendChild").mockImplementation((node) => node);
    const importModule = vi.fn().mockResolvedValue({ version: () => "v0.13.0" });
    setMdmarkImportForTest(importModule);
    // 実行
    await loadLibrary("mdmark");
    // 検証
    expect(importModule).toHaveBeenCalledWith(`${MDMARK_CDN}@0.13.0/dist/index.js`);
    const link = append.mock.calls[0]?.[0] as HTMLLinkElement;
    expect(link.href).toBe(`${MDMARK_CDN}@0.13.0/dist/index.css`);
    expect(link.getAttribute("integrity")).toBeNull();
  });

  // 配る書き出しは HTML が中に持つ配布ファイルを読み込む（正常系）
  test("load_library_when_embedded", async () => {
    // 準備
    const marked = { parse: () => "" };
    vi.stubGlobal("marked", marked);
    for (const [id, text] of [
      ["mindmap-mdmark", "export const version = () => 'v';"],
      ["mindmap-mdmark-map", "export const map = 1;"],
    ]) {
      const element = document.createElement("script");
      element.type = "text/plain";
      element.id = id as string;
      element.textContent = text as string;
      document.body.append(element);
    }
    // jsdom は Blob の URL を持たないため、URL を返却するだけの実装を配置する
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:mdmark"), revokeObjectURL: vi.fn() });
    const append = vi.spyOn(document.head, "appendChild");
    const setPartModuleLoader = vi.fn();
    const importModule = vi.fn().mockResolvedValue({ setPartModuleLoader });
    setMdmarkImportForTest(importModule);
    // 実行
    const loadedMarked = await loadLibrary("marked");
    await loadLibrary("mdmark");
    // 検証
    expect(loadedMarked).toBe(marked);
    expect(append).not.toHaveBeenCalled();
    expect(String(importModule.mock.calls[0]?.[0])).toMatch(/^blob:/);
    expect(setPartModuleLoader).toHaveBeenCalledWith({ name: "map", loader: expect.any(Function) as unknown });
    document.body.replaceChildren();
  });
});

describe("syntaxUrl", () => {
  // 配る書き出しとサーバーの配信で読み込み先を切り替える（正常系）
  test.each([
    { name: "export", embedded: true, expected: "./highlightjs/" },
    { name: "served", embedded: false, expected: "https://cdn.jsdelivr.net/npm/@highlightjs/cdn-assets@11.12.0/es/" },
  ])("syntax_url ($name)", ({ embedded, expected }) => {
    // 準備
    const element = document.createElement("script");
    element.type = "text/plain";
    element.id = embedded ? "mindmap-mdmark" : "other";
    document.body.append(element);
    // 実行
    const url = syntaxUrl();
    // 検証
    expect(url).toBe(expected);
    document.body.replaceChildren();
  });
});

describe("mdmarkMediaConfig", () => {
  // 設定の値を返却し、無ければ既定にする（正常系）
  test.each([
    { name: "specified", settings: { media: { "max-height": "60%" } }, expected: "60%" },
    { name: "empty_media", settings: { media: {} }, expected: "40%" },
    { name: "no_media", settings: { version: "latest" }, expected: "40%" },
    { name: "unset", settings: undefined, expected: "40%" },
  ])("mdmark_media_config ($name)", ({ settings, expected }) => {
    // 準備
    setMdmarkSettings({ settings, ref: undefined });
    // 実行・検証
    expect(mdmarkMediaConfig()).toEqual({ "max-height": expected });
  });
});
