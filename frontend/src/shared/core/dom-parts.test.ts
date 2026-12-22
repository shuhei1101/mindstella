import { describe, expect, test } from "vitest";

import { markupIcon } from "@/shared/core/dom-parts";

describe("markupIcon", () => {
  // 本文の中のアイコンの大きさ・線の太さを画面のアイコンと同じにし、読み上げから除外する（正常系）
  test("markup_icon", () => {
    // 実行
    const icon = markupIcon("copy");
    // 検証
    expect(icon.tagName.toLowerCase()).toBe("svg");
    expect(icon).toHaveAttribute("width", "16");
    expect(icon).toHaveAttribute("height", "16");
    expect(icon).toHaveAttribute("stroke-width", "1.75");
    expect(icon).toHaveAttribute("aria-hidden", "true");
    expect(icon).toHaveClass("icon");
  });
});
