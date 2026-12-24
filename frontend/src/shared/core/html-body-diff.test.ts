import { describe, expect, test, vi } from "vitest";

import { htmlBodyDiff } from "@/shared/core/html-body-diff";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

describe("htmlBodyDiff", () => {
  // 範囲の差分の 2 つの描いた結果に、変更前と変更後のマーカーを付ける（正常系）
  test("html_body_diff_when_range", () => {
    // 準備
    const beforeView = document.createElement("article");
    const afterView = document.createElement("section");
    // 実行
    const diff = htmlBodyDiff({ before: "<p>前</p>", after: "<p>今</p>", marked: "<p>今</p>", initial: "raw", beforeView, afterView, heading: "埋め込んだ HTML" });
    // 検証
    expect(beforeView.parentElement?.dataset["rangeView"]).toBe("before");
    expect(afterView.parentElement?.dataset["rangeView"]).toBe("after");
    expect(diff?.querySelectorAll("[data-range-view]")).toHaveLength(2);
  });
});
