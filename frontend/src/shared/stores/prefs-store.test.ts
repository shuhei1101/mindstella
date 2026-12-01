import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { readBodyScrolls, readPrefs, useFocusAfterAddTarget, writeBodyScroll, writePrefs } from "@/shared/stores/prefs-store";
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

describe("readBodyScrolls", () => {
  beforeEach(() => sessionStorage.clear());

  // 書き込んだ位置を読み込む（正常系）
  test("read_body_scrolls", () => {
    // 実行
    writeBodyScroll("D-1", 120);
    writeBodyScroll("T-2", 40);
    // 検証
    expect(readBodyScrolls()).toEqual({ "D-1": 120, "T-2": 40 });
    expect(sessionStorage.getItem("mindmap-body-scroll")).toBe('{"D-1":120,"T-2":40}');
  });

  // 壊れた値は読み込まない（異常系）
  test("read_body_scrolls_when_broken", () => {
    // 準備
    sessionStorage.setItem("mindmap-body-scroll", '{"D-1":-1,"T-1":"x","R-1":5}');
    // 実行・検証
    expect(readBodyScrolls()).toEqual({ "R-1": 5 });
    sessionStorage.setItem("mindmap-body-scroll", "not json");
    expect(readBodyScrolls()).toEqual({});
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
