import { describe, expect, test, vi } from "vitest";

import { cellRenderer, type MdmarkTableRow } from "@/shared/adapters/mdmark-elements";

describe("cellRenderer", () => {
  // どちらの呼ばれ方でも行を渡す（正常系）
  test.each([
    { name: "legacy", call: (render: ReturnType<typeof cellRenderer>, row: MdmarkTableRow) => render("a", row) },
    { name: "object", call: (render: ReturnType<typeof cellRenderer>, row: MdmarkTableRow) => render({ value: "a", row }) },
  ])("cell_renderer ($name)", ({ call }) => {
    // 準備
    const row: MdmarkTableRow = { key: "r-1", values: {} };
    const node = document.createElement("span");
    const draw = vi.fn(() => node);
    // 実行
    const result = call(cellRenderer(draw), row);
    // 検証
    expect(draw).toHaveBeenCalledTimes(1);
    expect(draw).toHaveBeenCalledWith(row);
    expect(result).toBe(node);
  });
});
