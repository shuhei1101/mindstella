import { describe, expect, test } from "vitest";

import { pageTurnOf, siblingOf, useListOrderStore } from "@/shared/stores/list-order-store";

describe("siblingOf", () => {
  // 前後を求める（正常系）
  test.each([
    { orders: [["D-2", "D-4", "D-5"]], id: "D-4", expected: { position: 2, total: 3, prev: "D-2", next: "D-5" } },
    { orders: [["D-2", "D-4", "D-5"]], id: "D-2", expected: { position: 1, total: 3, prev: null, next: "D-4" } },
    { orders: [["D-2", "D-4", "D-5"]], id: "D-9", expected: null },
    { orders: [["D-1"], ["D-2", "D-3"]], id: "D-3", expected: { position: 2, total: 2, prev: "D-2", next: null } },
  ])("sibling_of", ({ orders, id, expected }) => {
    // 実行・検証
    expect(siblingOf({ orders, id })).toEqual(expected);
  });
});

describe("pageTurnOf", () => {
  /** 1 から始まる ID の並び */
  const idsOf = (prefix: string): string[] => Array.from({ length: 51 }, (_, at) => `${prefix}-${String(at + 1)}`);

  // 一覧とボードの列のページを求める（正常系）
  test.each([
    { orders: [idsOf("R")], statuses: [], id: "R-50", expected: { page: 1 } },
    { orders: [idsOf("R")], statuses: [], id: "R-51", expected: { page: 2 } },
    { orders: [idsOf("R")], statuses: [], id: "R-99", expected: null },
    { orders: [idsOf("T"), ["T-60"]], statuses: ["保留", "完了"], id: "T-51", expected: { page: 2, status: "保留" } },
    { orders: [idsOf("T"), ["T-60"]], statuses: ["保留", "完了"], id: "T-60", expected: { page: 1, status: "完了" } },
  ])("page_turn_of ($id)", ({ orders, statuses, id, expected }) => {
    // 実行・検証
    expect(pageTurnOf({ orders, statuses, id })).toEqual(expected);
  });
});

describe("useListOrderStore", () => {
  // 一覧で場所を表示する項目は、画面を移るときの clear で削除しない（正常系）
  test("list_order_store_when_locate", () => {
    // 準備
    const store = useListOrderStore.getState();
    // 実行
    store.requestLocate({ id: "A-3", tab: "docs" });
    store.clear();
    const kept = useListOrderStore.getState().locating;
    useListOrderStore.getState().finishLocate();
    // 検証
    expect(kept).toEqual({ id: "A-3", tab: "docs" });
    expect(useListOrderStore.getState().locating).toBeNull();
  });
});
