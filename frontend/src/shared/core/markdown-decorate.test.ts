import { describe, expect, test } from "vitest";

import { decorateMarkdown } from "@/shared/core/markdown-decorate";

describe("decorateMarkdown", () => {
  // 差分のブロックを持つ本文も開いた状態で畳めるようにする（正常系）
  test("decorate_markdown_when_diff_blocks", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = [
      "<h2>目的</h2>",
      '<div class="mdmark-diff-block" data-diff="added"><p>追加した段落</p></div>',
      "<p>前からの段落</p>",
      "<h2>保存先</h2>",
      "<p>保存先の段落</p>",
    ].join("");
    // 実行
    decorateMarkdown({ root, fold: true });
    // 検証
    const buttons = [...root.querySelectorAll<HTMLButtonElement>("h2 > button.md-fold")];
    expect(buttons.map((button) => button.getAttribute("aria-expanded"))).toEqual(["true", "true"]);
    const purposeBody = root.querySelector("h2")?.nextElementSibling;
    expect(purposeBody?.querySelector(".mdmark-diff-block")).not.toBeNull();
    buttons[0]?.click();
    expect(purposeBody?.hasAttribute("hidden")).toBe(true);
  });

  // 右側の目次をオンにして mdmark が本文を `.mdmark-content` に入れても、その中の見出しに開閉を配置する（正常系）
  test("decorate_markdown_when_side_toc", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = [
      '<div class="mdmark-content"><h2>目的</h2><p>目的の段落</p><h2>保存先</h2><p>保存先の段落</p></div>',
      '<aside class="mdmark-side-toc"><nav><h2>目次</h2></nav></aside>',
    ].join("");
    // 実行
    decorateMarkdown({ root, fold: true });
    // 検証
    expect(root.querySelectorAll(".mdmark-content > h2 > button.md-fold")).toHaveLength(2);
    expect(root.querySelector(".mdmark-side-toc button.md-fold")).toBeNull();
  });
});
