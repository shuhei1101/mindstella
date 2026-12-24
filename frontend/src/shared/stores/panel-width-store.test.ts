import { afterEach, describe, expect, test } from "vitest";

import { currentDetailWidth, currentLeftWidth, detailPanelMax, leftPanelMax, panelEdgeGap, readStoredWidth, usePanelWidthStore } from "@/shared/stores/panel-width-store";

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  history.replaceState(null, "", "/");
  usePanelWidthStore.setState({ leftWidth: null, detailWidth: null });
});

describe("readStoredWidth", () => {
  // 残した幅か既定を返却する（正常系）
  test.each([
    { name: "残した幅", stored: "520", expected: 520 },
    { name: "無い", stored: null, expected: 384 },
    { name: "数でない", stored: "abc", expected: 384 },
    { name: "正の整数でない", stored: "0", expected: 384 },
  ])("read_stored_width: $name", ({ stored, expected }) => {
    // 準備
    history.replaceState(null, "", "/w/mindstella-x-1/");
    if (stored !== null) localStorage.setItem("mindmap-left-panel-width:mindstella-x-1", stored);
    // 実行・検証
    expect(readStoredWidth({ key: "mindmap-left-panel-width", fallback: 384 })).toBe(expected);
  });
});

describe("leftPanelMax", () => {
  // 左のパネルの上限は表示の幅から余白を引いた幅（正常系）
  test.each([
    { name: "表示の幅 1440", viewport: 1440, expected: 1396 },
    { name: "表示の幅 1000", viewport: 1000, expected: 956 },
    { name: "表示の幅 901", viewport: 901, expected: 857 },
    { name: "下限を下回らない", viewport: 340, expected: 320 },
  ])("left_panel_max: $name", ({ viewport, expected }) => {
    // 実行・検証
    expect(leftPanelMax(viewport)).toBe(expected);
  });
});

describe("detailPanelMax", () => {
  // 詳細パネルの上限は表示の幅から余白を引いた幅（正常系）
  test.each([
    { name: "表示の幅 1440", viewport: 1440, expected: 1396 },
    { name: "表示の幅 1100", viewport: 1100, expected: 1056 },
    { name: "表示の幅 1000", viewport: 1000, expected: 956 },
    { name: "下限を下回る", viewport: 500, expected: 480 },
  ])("detail_panel_max: $name", ({ viewport, expected }) => {
    // 実行・検証
    expect(detailPanelMax(viewport)).toBe(expected);
  });
});

describe("panelEdgeGap", () => {
  // 余白は 44px で、表示の幅の 1/10 を超えない（正常系）
  test.each([
    { name: "表示の幅 1920", viewport: 1920, expected: 44 },
    { name: "表示の幅 440", viewport: 440, expected: 44 },
    { name: "表示の幅 439", viewport: 439, expected: 43 },
    { name: "表示の幅 300", viewport: 300, expected: 30 },
  ])("panel_edge_gap: $name", ({ viewport, expected }) => {
    // 実行・検証
    expect(panelEdgeGap(viewport)).toBe(expected);
  });
});

describe("usePanelWidthStore", () => {
  // 確定したときだけ保存領域に記載する（正常系）
  test("commit_left_width", () => {
    // 準備
    const { setLeftWidth, commitLeftWidth } = usePanelWidthStore.getState();
    // 実行
    setLeftWidth(500);
    const beforeCommit = localStorage.getItem("mindmap-left-panel-width");
    commitLeftWidth(520);
    // 検証
    expect(beforeCommit).toBeNull();
    expect(localStorage.getItem("mindmap-left-panel-width")).toBe("520");
    expect(usePanelWidthStore.getState().leftWidth).toBe(520);
  });
});

describe("usePanelWidthStore（別のタブ）", () => {
  // 確定した幅は、新しいタブ（タブごとの保存領域が空・ストアが未適用）で開いても読み込む（正常系・#807）
  test.each([
    { name: "左のパネル", commit: (width: number) => { usePanelWidthStore.getState().commitLeftWidth(width); }, current: () => currentLeftWidth({ leftWidth: null }) },
    { name: "詳細パネル", commit: (width: number) => { usePanelWidthStore.getState().commitDetailWidth(width); }, current: () => currentDetailWidth({ detailWidth: null }) },
  ])("panel_width_when_new_tab: $name", ({ commit, current }) => {
    // 準備
    history.replaceState(null, "", "/w/mindstella-x-1/");
    commit(520);
    // 実行（新しいタブで開く）
    sessionStorage.clear();
    // 検証
    expect(current()).toBe(520);
  });
});

describe("currentLeftWidth", () => {
  // 適用した幅か、まだなら保存領域の幅を返却する（正常系）
  test.each([
    { name: "まだ適用していない", leftWidth: null, expected: 520 },
    { name: "適用した", leftWidth: 500, expected: 500 },
  ])("current_left_width: $name", ({ leftWidth, expected }) => {
    // 準備
    localStorage.setItem("mindmap-left-panel-width", "520");
    usePanelWidthStore.setState({ leftWidth });
    // 実行・検証
    expect(currentLeftWidth(usePanelWidthStore.getState())).toBe(expected);
  });
});
