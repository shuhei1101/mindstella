import { describe, expect, test } from "vitest";

import { fitPages, type ListPages, pageCountOf, pageOf, pagePatchOf, pagesHaving } from "@/shared/core/paging";

/** 1 から始まる `R-` の ID の並び */
const idsOf = (count: number): string[] => Array.from({ length: count }, (_, at) => `R-${String(at + 1)}`);

describe("pageCountOf", () => {
  // 境界の件数（正常系）
  test.each([
    { total: 0, expected: 1 },
    { total: 50, expected: 1 },
    { total: 51, expected: 2 },
    { total: 101, expected: 3 },
  ])("page_count_of ($total)", ({ total, expected }) => {
    // 実行・検証
    expect(pageCountOf(total)).toBe(expected);
  });
});

describe("pageOf", () => {
  // 範囲の内と外（正常系）
  test.each([
    { total: 101, page: 1, expected: { page: 1, first: "R-1", count: 50 } },
    { total: 101, page: 3, expected: { page: 3, first: "R-101", count: 1 } },
    { total: 101, page: 9, expected: { page: 3, first: "R-101", count: 1 } },
    { total: 101, page: 0, expected: { page: 1, first: "R-1", count: 50 } },
    { total: 0, page: 1, expected: { page: 1, first: undefined, count: 0 } },
  ])("page_of ($total, $page)", ({ total, page, expected }) => {
    // 実行
    const result = pageOf({ items: idsOf(total), page });
    // 検証
    expect({ page: result.page, first: result.items[0], count: result.items.length }).toEqual(expected);
  });
});

describe("pagesHaving", () => {
  // 含むページのみを重複なしに返却する（正常系）
  test("pages_having", () => {
    // 実行
    const result = pagesHaving({ order: idsOf(101), ids: new Set(["R-1", "R-2", "R-101", "R-999"]) });
    // 検証
    expect(result).toEqual(new Set([1, 3]));
  });
});

describe("pagePatchOf", () => {
  // 一覧と列のページを書き分け、1 ページ目を除く（正常系）
  test.each([
    { name: "list", current: {}, turn: { page: 2 }, expected: { page: 2, pages: undefined } },
    { name: "list_first", current: { page: 2 }, turn: { page: 1 }, expected: { page: undefined, pages: undefined } },
    { name: "column", current: { pages: { 保留: 2 } }, turn: { page: 2, status: "完了" }, expected: { page: undefined, pages: { 保留: 2, 完了: 2 } } },
    { name: "column_first", current: { pages: { 保留: 2 } }, turn: { page: 1, status: "保留" }, expected: { page: undefined, pages: undefined } },
  ])("page_patch_of ($name)", ({ current, turn, expected }) => {
    // 実行・検証
    expect(pagePatchOf({ current, turn })).toStrictEqual(expected);
  });
});

describe("fitPages", () => {
  // 超えたページのみを置き換える（正常系）
  test.each<{ name: string; current: ListPages; totals: { status: string | null; total: number }[]; expected: ListPages | null }>([
    { name: "over", current: { page: 9 }, totals: [{ status: null, total: 51 }], expected: { page: 2 } },
    { name: "to_first", current: { page: 2 }, totals: [{ status: null, total: 50 }], expected: {} },
    { name: "fits", current: { page: 2 }, totals: [{ status: null, total: 51 }], expected: null },
    { name: "columns", current: { pages: { 保留: 3, 完了: 2 } }, totals: [{ status: "保留", total: 51 }, { status: "完了", total: 51 }], expected: { pages: { 保留: 2, 完了: 2 } } },
  ])("fit_pages ($name)", ({ current, totals, expected }) => {
    // 実行・検証
    expect(fitPages({ current, totals })).toEqual(expected);
  });
});
