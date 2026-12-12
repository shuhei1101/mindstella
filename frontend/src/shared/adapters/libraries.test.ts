import { afterEach, describe, expect, test, vi } from "vitest";

import {
  loadLibrary,
  mdmarkMapConfig,
  mdmarkUrls,
  resetLibrariesForTest,
  setMdmarkImportForTest,
  setMdmarkSettings,
} from "@/shared/adapters/libraries";

const MDMARK_CDN = "https://cdn.jsdelivr.net/gh/shuhei1101/mdmark";

const fireOn = (succeed: boolean) =>
  vi.spyOn(document.head, "appendChild").mockImplementation((node) => {
    const element = node as HTMLScriptElement;
    queueMicrotask(() => element.dispatchEvent(new Event(succeed ? "load" : "error")));
    return node;
  });

afterEach(() => {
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

describe("setMdmarkSettings", () => {
  // ref から URL を決め、無ければ develop（正常系）
  test.each([
    { name: "unset", settings: undefined, given: undefined, ref: "develop", map: undefined },
    {
      name: "latest",
      settings: { version: "latest" },
      given: "0123456789abcdef0123456789abcdef01234567",
      ref: "0123456789abcdef0123456789abcdef01234567",
      map: undefined,
    },
    {
      name: "tag",
      settings: { version: "v0.13.0", map: { kinds: { llm: {} } } },
      given: "v0.13.0",
      ref: "v0.13.0",
      map: { kinds: { llm: {} } },
    },
  ])("set_mdmark_settings ($name)", ({ settings, given, ref, map }) => {
    // 実行
    setMdmarkSettings(settings, given);
    // 検証
    expect(mdmarkUrls().js).toBe(`${MDMARK_CDN}@${ref}/dist/index.js`);
    expect(mdmarkMapConfig()).toEqual(map);
  });
});

describe("loadLibrary (mdmark)", () => {
  // mdmark は設定のバージョンの URL から integrity なしで読み込む（正常系）
  test("load_library_when_mdmark", async () => {
    // 準備
    setMdmarkSettings({ version: "v0.13.0" }, "v0.13.0");
    const append = vi.spyOn(document.head, "appendChild").mockImplementation((node) => node);
    const importModule = vi.fn().mockResolvedValue({ version: () => "v0.13.0" });
    setMdmarkImportForTest(importModule);
    // 実行
    await loadLibrary("mdmark");
    // 検証
    expect(importModule).toHaveBeenCalledWith(`${MDMARK_CDN}@v0.13.0/dist/index.js`);
    const link = append.mock.calls[0]?.[0] as HTMLLinkElement;
    expect(link.href).toBe(`${MDMARK_CDN}@v0.13.0/dist/index.css`);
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
