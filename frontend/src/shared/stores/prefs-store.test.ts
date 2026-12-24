import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { bodySectionMemory, readBodyScroll, readPrefs, useFocusAfterAddTarget, writeBodyScroll, writePrefs } from "@/shared/stores/prefs-store";
import { PREFS_KEY } from "@/shared/stores/theme-store";

describe("readPrefs", () => {
  // 読み込めない JSON（異常系）
  test("read_prefs_when_invalid", () => {
    // 準備
    localStorage.setItem(PREFS_KEY, "{壊れた");
    // 実行・検証
    expect(readPrefs()).toEqual({});
  });

  // 前のバージョンの項目を含む JSON を読み込める（正常系）
  test("read_prefs_when_legacy_written", () => {
    // 準備
    const legacy = {
      columns: { decisions: { hidden: ["phase"], pinTo: "title" } },
      filters: { decisions: { status: ["保留"] } },
      diffSel: "V-1",
      minimap: false,
      bodyLayout: "side",
      tablePin: false,
    };
    localStorage.setItem(PREFS_KEY, JSON.stringify(legacy));
    // 実行・検証
    expect(readPrefs()).toMatchObject(legacy);
  });
});

describe("writePrefs", () => {
  // 知らない項目を残す（正常系）
  test("write_prefs", () => {
    // 準備
    localStorage.setItem(PREFS_KEY, JSON.stringify({ theme: "dark", kinds: ["decisions"], commentsPinned: true }));
    // 実行
    writePrefs({ minimap: false });
    // 検証
    expect(JSON.parse(localStorage.getItem(PREFS_KEY) as string)).toEqual({ theme: "dark", kinds: ["decisions"], commentsPinned: true, minimap: false });
  });

  // ワークスペースごとのキーに書き込む（正常系）
  test("write_prefs_when_workspace_path", () => {
    // 準備
    localStorage.clear();
    history.replaceState(null, "", "/w/mindstella-x-1/");
    // 実行
    writePrefs({ minimap: false });
    // 検証
    expect(JSON.parse(localStorage.getItem(`${PREFS_KEY}:mindstella-x-1`) as string)).toEqual({ minimap: false });
    expect(localStorage.getItem(PREFS_KEY)).toBeNull();
  });

  // 1 文字のショートカットの上書きを書き込み、読み込める（正常系）
  test("write_prefs_when_single_key_shortcuts", () => {
    // 準備
    localStorage.clear();
    writePrefs({ minimap: false });
    // 実行
    writePrefs({ singleKeyShortcuts: false });
    // 検証
    expect(readPrefs().singleKeyShortcuts).toBe(false);
    expect(readPrefs().minimap).toBe(false);
  });

  afterEach(() => {
    history.replaceState(null, "", "/");
  });
});

describe("readBodyScroll", () => {
  beforeEach(() => { sessionStorage.clear(); });

  // 書き込んだ位置をタブごとに取り出す（正常系）
  test("read_body_scroll", () => {
    // 実行
    writeBodyScroll({ id: "D-1", tab: "main", top: 100 });
    writeBodyScroll({ id: "D-1", tab: "related", top: 200 });
    writeBodyScroll({ id: "D-2", tab: "main", top: 50 });
    // 検証
    expect(readBodyScroll({ id: "D-1", tab: "main" })).toBe(100);
    expect(readBodyScroll({ id: "D-1", tab: "related" })).toBe(200);
    expect(readBodyScroll({ id: "D-1", tab: "comments" })).toBeUndefined();
    expect(readBodyScroll({ id: "D-2", tab: "main" })).toBe(50);
  });

  // 項目の ID ごとの値を本文のタブの位置として扱う（正常系）
  test("read_body_scroll_when_legacy", () => {
    // 準備
    sessionStorage.setItem("mindmap-body-scroll", '{"D-1":300}');
    // 実行・検証
    expect(readBodyScroll({ id: "D-1", tab: "main" })).toBe(300);
    expect(readBodyScroll({ id: "D-1", tab: "related" })).toBeUndefined();
  });

  // 壊れた値は位置にしない（異常系）
  test.each([
    ["main が負の数", '{"D-1":{"main":-1}}'],
    ["main が文字", '{"D-1":{"main":"x"}}'],
    ["読み込めない JSON", "not json"],
    ["配列", "[1]"],
  ])("read_body_scroll_when_broken（%s）", (_label, stored) => {
    // 準備
    sessionStorage.setItem("mindmap-body-scroll", stored);
    // 実行・検証
    expect(readBodyScroll({ id: "D-1", tab: "main" })).toBeUndefined();
  });
});

describe("writeBodyScroll", () => {
  beforeEach(() => { sessionStorage.clear(); });

  // 項目の ID ごとの値を本文のタブへ移して書き込む（正常系）
  test("write_body_scroll_when_legacy", () => {
    // 準備
    sessionStorage.setItem("mindmap-body-scroll", '{"D-1":300,"D-2":40}');
    // 実行
    writeBodyScroll({ id: "D-1", tab: "related", top: 50 });
    // 検証
    expect(JSON.parse(sessionStorage.getItem("mindmap-body-scroll") ?? "null")).toEqual({ "D-1": { main: 300, related: 50 }, "D-2": 40 });
  });
});

describe("useFocusAfterAddTarget", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  // 上書きと端末の種類で移動先を返却する（正常系）
  test.each([
    { name: "auto_fine", stored: {}, coarse: false, expected: "input" },
    { name: "auto_coarse", stored: {}, coarse: true, expected: "submit" },
    { name: "input_coarse", stored: { focusAfterAdd: "input" }, coarse: true, expected: "input" },
  ])("use_focus_after_add_target ($name)", ({ stored, coarse, expected }) => {
    // 準備
    localStorage.setItem(PREFS_KEY, JSON.stringify(stored));
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query === "(pointer: coarse)" && coarse,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    // 実行
    const { result } = renderHook(() => useFocusAfterAddTarget());
    // 検証
    expect(result.current).toBe(expected);
  });
});

describe("writePrefs favorites", () => {
  // お気に入りと 2 つの上書きを書き込み、参照できる（正常系）
  test("write_prefs_when_favorites", () => {
    // 準備
    localStorage.clear();
    writePrefs({ minimap: false });
    // 実行
    writePrefs({ favorites: ["D-1"], favoritesFirst: false, favoritesOnly: true });
    // 検証
    expect(readPrefs()).toMatchObject({ favorites: ["D-1"], favoritesFirst: false, favoritesOnly: true, minimap: false });
  });
});

describe("bodySectionMemory", () => {
  beforeEach(() => { sessionStorage.clear(); });
  afterEach(() => vi.restoreAllMocks());

  // 書き込んだ開閉を項目と見出しごとに取り出す（正常系）
  test("body_section_memory", () => {
    // 実行
    bodySectionMemory("A-1").write({ heading: "記録", state: { open: true, marker: "closed" } });
    bodySectionMemory("A-1").write({ heading: "補足", state: { open: false, marker: "open" } });
    bodySectionMemory("A-2").write({ heading: "記録", state: { open: false, marker: "open" } });
    // 検証
    expect(bodySectionMemory("A-1").read()).toEqual({ 記録: { open: true, marker: "closed" }, 補足: { open: false, marker: "open" } });
    expect(bodySectionMemory("A-2").read()).toEqual({ 記録: { open: false, marker: "open" } });
  });

  // 読み込めない記録は無いものとして扱う（異常系）
  test.each([
    ["読み込めない JSON", "not json"],
    ["配列", "[1]"],
    ["開閉が真偽値でない", '{"A-1":{"記録":{"open":"yes"}}}'],
  ])("body_section_memory_when_invalid（%s）", (_label, stored) => {
    // 準備
    sessionStorage.setItem("mindmap-body-sections", stored);
    // 実行・検証
    expect(bodySectionMemory("A-1").read()).toEqual({});
  });

  // 書き込めない保存領域でも例外を送出しない（異常系）
  test("body_section_memory_when_storage_unavailable", () => {
    // 準備
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("QuotaExceededError");
    });
    // 実行・検証
    expect(() => { bodySectionMemory("A-1").write({ heading: "記録", state: { open: true, marker: "closed" } }); }).not.toThrow();
  });
});
