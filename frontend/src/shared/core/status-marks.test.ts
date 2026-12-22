import { describe, expect, test } from "vitest";

import { statusMarkElement, statusMarkMarkup } from "@/shared/core/status-marks";

describe("statusMarkMarkup", () => {
  // 決めた状態のみ形状を返却する（正常系）
  test.each([
    { status: "決定済み", expected: expect.stringMatching(/^<circle/) as unknown },
    { status: "無い状態", expected: null },
    { status: undefined, expected: null },
  ])("status_mark_markup $status", ({ status, expected }) => {
    // 実行・検証
    expect(statusMarkMarkup(status)).toEqual(expected);
  });
});

describe("statusMarkElement", () => {
  // 読み上げから除外した 10px の SVG を作る（正常系）
  test("status_mark_element", () => {
    // 実行
    const mark = statusMarkElement("完了");
    // 検証
    expect(mark?.tagName).toBe("svg");
    // `template` の中の要素は文書に属さず、jest-dom の matcher を使用できない
    expect(mark?.getAttribute("class")).toBe("st-mark");
    expect(mark?.getAttribute("width")).toBe("10");
    expect(mark?.getAttribute("height")).toBe("10");
    expect(mark?.getAttribute("aria-hidden")).toBe("true");
    expect([...(mark?.children ?? [])].map((child) => child.tagName)).toEqual(["circle", "path"]);
  });

  // 形状が無い状態は要素を作らない（正常系）
  test.each(["無い状態", undefined])("status_mark_element_when_unknown %s", (status) => {
    // 実行・検証
    expect(statusMarkElement(status)).toBeNull();
  });
});
