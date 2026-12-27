import { afterEach, describe, expect, test, vi } from "vitest";

import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { dropLegacyScreenState, dropListPages, readListPages, readListScroll, readScreenState, writeListPages, writeListScroll, writeScreenState } from "@/shared/stores/screen-state-store";
import { PREFS_KEY } from "@/shared/stores/theme-store";

/** 配る書き出しの、記録の埋め込みの要素を配置する */
const embed = (): void => {
  const data = document.createElement("script");
  data.type = "application/json";
  data.id = "mindmap-data";
  data.textContent = '{"settings":{}}';
  document.body.append(data);
};

afterEach(() => {
  dropListPages(null);
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
  document.body.replaceChildren();
  resetEmbeddedDataForTest();
  history.replaceState(null, "", "/");
});

describe("readScreenState", () => {
  // 読み込めない JSON（異常系）
  test("read_screen_state_when_invalid", () => {
    // 準備
    sessionStorage.setItem("mindmap-filters", "{broken");
    // 実行・検証
    expect(readScreenState()).toEqual({});
    // 準備
    sessionStorage.setItem("mindmap-filters", JSON.stringify({ tagMatch: { tasks: "both" } }));
    // 実行・検証
    expect(readScreenState().tagMatch?.["tasks"]).toBeUndefined();
  });
});

describe("writeScreenState", () => {
  // そのタブの保存領域に書き込み、端末の保存領域に書き込まない（正常系）
  test("write_screen_state", () => {
    // 準備
    history.replaceState(null, "", "/w/mindstella-x-1/");
    // 実行
    writeScreenState({ filters: { tasks: { tags: ["画面"] } } });
    // 検証
    expect(JSON.parse(sessionStorage.getItem("mindmap-filters:mindstella-x-1") ?? "{}")).toEqual({ filters: { tasks: { tags: ["画面"] } } });
    expect(localStorage.length).toBe(0);
  });

  // 配る書き出しでは保存領域に書き込まない（正常系）
  test("write_screen_state_when_embedded", () => {
    // 準備
    embed();
    // 実行
    writeScreenState({ filters: { tasks: { tags: ["画面"] } } });
    // 検証
    expect(sessionStorage.length).toBe(0);
    expect(readScreenState().filters).toEqual({ tasks: { tags: ["画面"] } });
  });
});

describe("writeScreenState とページ", () => {
  // 絞り込みを変えた画面のページのみを削除する（正常系）
  test.each([
    { name: "filters", patch: { filters: { docs: { status: ["確認中"] } } }, dropped: true },
    { name: "tag_match", patch: { tagMatch: { docs: "any" as const } }, dropped: true },
    { name: "tag_expr", patch: { tagExpr: { docs: '{"or":[]}' } }, dropped: true },
    { name: "same", patch: { filters: { docs: { status: ["完成"] } }, tagMatch: { docs: "all" as const } }, dropped: false },
    { name: "diff", patch: { diffSel: "V-1" }, dropped: false },
  ])("write_screen_state_when_filters_changed ($name)", ({ patch, dropped }) => {
    // 準備
    writeScreenState({ filters: { docs: { status: ["完成"] } } });
    writeListPages({ tab: "docs", view: "cards", pages: { page: 2 } });
    writeListPages({ tab: "docs", view: "table", pages: { page: 3 } });
    writeListPages({ tab: "tasks", view: "board", pages: { pages: { 完了: 2 } } });
    // 実行
    writeScreenState(patch);
    // 検証
    expect([readListPages({ tab: "docs", view: "cards" }), readListPages({ tab: "docs", view: "table" })]).toEqual(dropped ? [{}, {}] : [{ page: 2 }, { page: 3 }]);
    expect(readListPages({ tab: "tasks", view: "board" })).toEqual({ pages: { 完了: 2 } });
  });
});

describe("dropLegacyScreenState", () => {
  // 残った条件だけを削除する（正常系）
  test("drop_legacy_screen_state", () => {
    // 準備
    localStorage.setItem(PREFS_KEY, JSON.stringify({ filters: { tasks: { status: ["保留"] } }, diffSel: "V-1", theme: "dark", columns: { tasks: { hidden: [], pinTo: null } } }));
    // 実行
    dropLegacyScreenState();
    // 検証
    expect(JSON.parse(localStorage.getItem(PREFS_KEY) ?? "{}")).toEqual({ theme: "dark", columns: { tasks: { hidden: [], pinTo: null } } });
    expect(sessionStorage.length).toBe(0);
  });
});

describe("readListScroll", () => {
  // 壊れた値は読み込まない（異常系）
  test("read_list_scroll_when_broken", () => {
    // 準備
    sessionStorage.setItem("mindmap-list-scroll", JSON.stringify({ "tasks:board": { top: -1, left: 0 }, "decisions:table": { top: "a", left: 0 } }));
    // 実行・検証
    expect(readListScroll({ key: "tasks:board", pages: {} })).toBeNull();
    expect(readListScroll({ key: "decisions:table", pages: {} })).toBeNull();
    // 準備
    sessionStorage.setItem("mindmap-list-scroll", "{broken");
    // 実行・検証
    expect(readListScroll({ key: "tasks:board", pages: {} })).toBeNull();
  });
});

describe("readListScroll とページ", () => {
  const position = { top: 400, left: 0 };

  // 別のページの位置は返却しない（正常系）
  test.each([
    { name: "same", written: { page: 2 }, pages: { page: 2 }, expected: position },
    { name: "other", written: { page: 2 }, pages: { page: 3 }, expected: null },
    { name: "first", written: { page: 2 }, pages: {}, expected: null },
  ])("read_list_scroll_when_page_differs ($name)", ({ written, pages, expected }) => {
    // 準備
    writeListScroll({ key: "docs:table", pages: written, position });
    // 実行・検証
    expect(readListScroll({ key: "docs:table", pages })).toEqual(expected);
  });

  // ページを持たない前の構造の値は、1 ページ目の位置として扱う（正常系）
  test.each([
    { name: "old_first", pages: {}, expected: position },
    { name: "old_second", pages: { page: 2 }, expected: null },
  ])("read_list_scroll_when_page_differs ($name)", ({ pages, expected }) => {
    // 準備
    sessionStorage.setItem("mindmap-list-scroll", JSON.stringify({ "docs:table": position }));
    // 実行・検証
    expect(readListScroll({ key: "docs:table", pages })).toEqual(expected);
  });
});

describe("writeListScroll", () => {
  // キーごとに残す（正常系）
  test("write_list_scroll", () => {
    // 実行
    writeListScroll({ key: "tasks:board", pages: {}, position: { top: 400, left: 20 } });
    writeListScroll({ key: "decisions:table", pages: {}, position: { top: 120, left: 0 } });
    // 検証
    expect(readListScroll({ key: "tasks:board", pages: {} })).toEqual({ top: 400, left: 20 });
    expect(readListScroll({ key: "decisions:table", pages: {} })).toEqual({ top: 120, left: 0 });
  });
});

describe("readListPages", () => {
  // 壊れた値は読まない（異常系）
  test.each([
    { name: "not_json", text: "{broken", expected: {} },
    { name: "first_page", text: JSON.stringify({ "tasks:board": { page: 1 } }), expected: {} },
    { name: "text", text: JSON.stringify({ "tasks:board": { page: "a" } }), expected: {} },
    { name: "zero", text: JSON.stringify({ "tasks:board": { pages: { 完了: 2, 保留: 0 } } }), expected: { pages: { 完了: 2 } } },
  ])("read_list_pages_when_broken ($name)", ({ text, expected }) => {
    // 準備
    sessionStorage.setItem("mindmap-list-page", text);
    // 実行・検証
    expect(readListPages({ tab: "tasks", view: "board" })).toEqual(expected);
  });
});

describe("writeListPages", () => {
  // 画面と表示形式の組ごとに持つ（正常系）
  test("write_list_pages", () => {
    // 実行
    writeListPages({ tab: "docs", view: "cards", pages: { page: 2 } });
    writeListPages({ tab: "docs", view: "table", pages: { page: 3 } });
    writeListPages({ tab: "tasks", view: "board", pages: { pages: { 完了: 2 } } });
    writeListPages({ tab: "docs", view: "cards", pages: {} });
    // 検証
    expect(readListPages({ tab: "docs", view: "cards" })).toEqual({});
    expect(readListPages({ tab: "docs", view: "table" })).toEqual({ page: 3 });
    expect(readListPages({ tab: "tasks", view: "board" })).toEqual({ pages: { 完了: 2 } });
  });

  // 保存領域を使えない環境では、開いている間だけ持つ（正常系）
  test.each([
    { name: "storage_error", prepare: () => { vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("書き込めない"); }); } },
    { name: "embedded", prepare: embed },
  ])("write_list_pages_when_memory ($name)", ({ prepare }) => {
    // 準備
    prepare();
    // 実行
    writeListPages({ tab: "docs", view: "cards", pages: { page: 2 } });
    // 検証
    expect(readListPages({ tab: "docs", view: "cards" })).toEqual({ page: 2 });
    expect(sessionStorage.getItem("mindmap-list-page")).toBeNull();
  });
});

describe("dropListPages", () => {
  // 画面ごとか全ての画面を削除する（正常系）
  test.each([
    { tab: "docs" as const, expected: [{}, {}, { pages: { 完了: 2 } }] },
    { tab: null, expected: [{}, {}, {}] },
  ])("drop_list_pages ($tab)", ({ tab, expected }) => {
    // 準備
    writeListPages({ tab: "docs", view: "cards", pages: { page: 2 } });
    writeListPages({ tab: "docs", view: "table", pages: { page: 3 } });
    writeListPages({ tab: "tasks", view: "board", pages: { pages: { 完了: 2 } } });
    // 実行
    dropListPages(tab);
    // 検証
    expect([readListPages({ tab: "docs", view: "cards" }), readListPages({ tab: "docs", view: "table" }), readListPages({ tab: "tasks", view: "board" })]).toEqual(expected);
  });
});
