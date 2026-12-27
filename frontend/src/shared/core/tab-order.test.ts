import { describe, expect, test } from "vitest";

import { DEFAULT_TAB_ORDER, isDefaultTabOrder, type MovableTab, moveTab, orderedTabs } from "@/shared/core/tab-order";

const LOGS_FIRST: MovableTab[] = ["logs", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes"];

describe("orderedTabs", () => {
  // 上書きの順に並べ、上書きに無いタブを末尾に既定の順で並べる（正常系）
  test.each([
    { name: "none", saved: null, expected: [...DEFAULT_TAB_ORDER] },
    { name: "all", saved: LOGS_FIRST, expected: LOGS_FIRST },
    { name: "partial", saved: ["terms", "docs"], expected: ["terms", "docs", "decisions", "external", "claude-md", "tasks", "research", "notes", "logs"] },
  ])("ordered_tabs ($name)", ({ saved, expected }) => {
    // 実行・検証
    expect(orderedTabs(saved)).toEqual(expected);
  });

  // 決めた値以外・重複・配列以外を参照しない（正常系）
  test.each([
    { name: "unknown_and_duplicate", saved: ["logs", "graph", "overview", "logs"], expected: LOGS_FIRST },
    { name: "string", saved: "logs", expected: [...DEFAULT_TAB_ORDER] },
    { name: "number", saved: 5, expected: [...DEFAULT_TAB_ORDER] },
  ])("ordered_tabs_when_invalid ($name)", ({ saved, expected }) => {
    // 実行・検証
    expect(orderedTabs(saved)).toEqual(expected);
  });
});

describe("moveTab", () => {
  // 前後へ移し、範囲外は両端に収める（正常系）
  test.each([
    { name: "to_first", tab: "logs", to: 0, expected: LOGS_FIRST },
    { name: "down", tab: "decisions", to: 1, expected: ["docs", "decisions", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"] },
    { name: "before_first", tab: "docs", to: -1, expected: ["docs", "decisions", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"] },
    { name: "after_last", tab: "docs", to: 99, expected: ["decisions", "external", "claude-md", "tasks", "research", "terms", "notes", "logs", "docs"] },
  ] as const)("move_tab ($name)", ({ tab, to, expected }) => {
    // 準備
    const order = [...DEFAULT_TAB_ORDER];
    // 実行
    const result = moveTab({ order, tab, to });
    // 検証
    expect(result).toEqual(expected);
    expect(order).toEqual(DEFAULT_TAB_ORDER);
  });
});

describe("isDefaultTabOrder", () => {
  // 既定の並びのみ真（正常系）
  test.each([
    { name: "same", order: [...DEFAULT_TAB_ORDER], expected: true },
    { name: "swapped", order: moveTab({ order: DEFAULT_TAB_ORDER, tab: "docs", to: 0 }), expected: false },
  ])("is_default_tab_order ($name)", ({ order, expected }) => {
    // 実行・検証
    expect(isDefaultTabOrder(order)).toBe(expected);
  });
});
