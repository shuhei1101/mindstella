import { describe, expect, test, vi } from "vitest";

import { decorateMarkdown, revealHeading, type SectionMemory, type SectionState } from "@/shared/core/markdown-decorate";

/** HTML から本文の要素を作る */
const bodyOf = (...html: string[]): HTMLElement => {
  const root = document.createElement("div");
  root.innerHTML = html.join("");
  return root;
};

/** 見出しの文言ごとの開閉のボタンの `aria-expanded`（ボタンが無ければ null） */
const expandedOf = (root: HTMLElement): Record<string, string | null> =>
  Object.fromEntries([...root.querySelectorAll<HTMLElement>("h1, h2, h3, h4")].map((heading) => [heading.textContent.trim(), heading.querySelector(":scope > button.md-fold")?.getAttribute("aria-expanded") ?? null]));

/** 記録の読み書きを記録する `memory` */
const fakeMemory = (stored: Record<string, SectionState>) => {
  const write = vi.fn<SectionMemory["write"]>();
  return { memory: { read: () => stored, write } satisfies SectionMemory, write };
};

/** 閉じる指定の見出しが持つ属性 */
const CLOSED = 'data-section-open="false"';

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
    const buttons = [...root.querySelectorAll<HTMLButtonElement>(".mdmark-content > h2 > button.md-fold")];
    expect(buttons.map((button) => button.getAttribute("data-tooltip"))).toEqual(["目的を開閉", "保存先を開閉"]);
    expect(buttons.map((button) => button.getAttribute("aria-label"))).toEqual(["目的を開閉", "保存先を開閉"]);
    expect(root.querySelector(".mdmark-side-toc button.md-fold")).toBeNull();
  });

  // 閉じる指定の見出しを、階層によらず閉じて描く（正常系）
  test("decorate_markdown_when_section_closed", () => {
    // 準備
    const root = bodyOf(`<h2 ${CLOSED}>記録</h2><p>記録の段落</p>`, "<h3>経緯</h3><p>経緯の段落</p>", `<h4 ${CLOSED}>詳細</h4><p>詳細の段落</p>`, "<h4>補足</h4><p>補足の段落</p>");
    // 実行
    decorateMarkdown({ root });
    // 検証
    expect(expandedOf(root)).toEqual({ 記録: "false", 経緯: "true", 詳細: "false", 補足: null });
    expect(root.querySelector("h2")?.nextElementSibling?.getAttribute("hidden")).toBe("until-found");
    expect(root.querySelector(`h4[${CLOSED}]`)?.nextElementSibling?.getAttribute("hidden")).toBe("until-found");
    expect(root.querySelector("h3")?.nextElementSibling?.hasAttribute("hidden")).toBe(false);
  });

  // 取り込み先の見出しは、閉じる指定のもののみを閉じる（正常系）
  test("decorate_markdown_when_included_section_closed", () => {
    // 準備
    const root = bodyOf('<div class="mdmark-include">', `<h2 ${CLOSED}>付録</h2><p>付録の段落</p>`, "<h2>参考</h2><p>参考の段落</p>", `<h2 ${CLOSED}>末尾</h2><p>末尾の段落</p>`, "</div>", '<p id="after">後ろの段落</p>');
    // 実行
    decorateMarkdown({ root });
    // 検証
    expect(expandedOf(root)).toEqual({ 付録: "false", 参考: null, 末尾: "false" });
    expect(root.querySelector("#after")?.parentElement).toBe(root);
  });

  // 変更を含むセクションは、閉じる指定でも上の階層ごと開く（正常系）
  test.each([
    { name: "mdmark_diff_block", changed: '<div class="mdmark-diff-block" data-diff="added"><p>追加した段落</p></div>' },
    { name: "html_mark", changed: '<div class="mdmark-html"><p data-df="add">追加した段落</p></div>' },
  ])("decorate_markdown_when_closed_section_changed ($name)", ({ changed }) => {
    // 準備
    const root = bodyOf(`<h2 ${CLOSED}>変更あり</h2>`, `<h3 ${CLOSED}>内側</h3>${changed}`, `<h2 ${CLOSED}>変更なし</h2><p>段落</p>`);
    // 実行
    decorateMarkdown({ root });
    // 検証
    expect(expandedOf(root)).toEqual({ 変更あり: "true", 内側: "true", 変更なし: "false" });
  });

  // 記録の指定が今と同じ場合のみ、記録の開閉で描く（正常系）
  test.each<{ name: string; stored: Record<string, SectionState>; expected: string }>([
    { name: "same_marker", stored: { 記録: { open: true, marker: "closed" } }, expected: "true" },
    { name: "marker_changed", stored: { 記録: { open: true, marker: "open" } }, expected: "false" },
    { name: "no_record", stored: {}, expected: "false" },
  ])("decorate_markdown_when_memory ($name)", ({ stored, expected }) => {
    // 準備
    const root = bodyOf(`<h2 data-heading="記録" ${CLOSED}>記録</h2><p>記録の段落</p>`);
    const { memory, write } = fakeMemory(stored);
    // 実行
    decorateMarkdown({ root, memory });
    // 検証
    expect(expandedOf(root)).toEqual({ 記録: expected });
    expect(write).not.toHaveBeenCalled();
  });

  // 開閉を変えると記録に書き込む（正常系）
  test.each([
    { name: "button", open: (root: HTMLElement) => root.querySelector<HTMLButtonElement>("button.md-fold")?.click() },
    { name: "beforematch", open: (root: HTMLElement) => root.querySelector("h2")?.nextElementSibling?.dispatchEvent(new Event("beforematch")) },
    { name: "reveal_heading", open: (root: HTMLElement) => { revealHeading({ root, slug: "台本" }); } },
  ])("decorate_markdown_when_toggled ($name)", ({ open }) => {
    // 準備
    const root = bodyOf(`<h2 data-heading="記録" ${CLOSED}>記録</h2>`, '<h3 data-heading="台本">台本</h3><p>台本の段落</p>');
    const { memory, write } = fakeMemory({});
    decorateMarkdown({ root, memory });
    // 実行
    open(root);
    // 検証
    expect(write.mock.calls).toEqual([[{ heading: "記録", state: { open: true, marker: "closed" } }]]);
    expect(expandedOf(root)["記録"]).toBe("true");
  });

  // 表の閉じた行の詳細の中の見出しは、包む行の詳細を全て開いてから示す（正常系）
  test("reveal_heading_when_in_row_detail", () => {
    // 準備（詳細の中の表の行の詳細に見出しを持ち、見出しを持たない行の詳細を並べる）
    const root = bodyOf(
      '<button aria-controls="detail-1"></button><button aria-controls="detail-2"></button><button aria-controls="detail-3"></button>',
      '<table><tbody><tr class="mdmark-row-detail" id="detail-1" hidden><td>',
      '<table><tbody><tr class="mdmark-row-detail" id="detail-2" hidden><td><h4 data-heading="経緯">経緯</h4></td></tr></tbody></table>',
      '</td></tr><tr class="mdmark-row-detail" id="detail-3" hidden><td>別の詳細</td></tr></tbody></table>',
    );
    const pressed: (string | null)[] = [];
    for (const button of root.querySelectorAll("button")) {
      button.addEventListener("click", () => {
        const id = button.getAttribute("aria-controls");
        pressed.push(id);
        root.querySelector(`#${String(id)}`)?.removeAttribute("hidden");
      });
    }
    // 実行（2 回目は、既に開いている）
    revealHeading({ root, slug: "経緯" });
    revealHeading({ root, slug: "経緯" });
    // 検証
    expect(pressed).toHaveLength(2);
    expect(new Set(pressed)).toEqual(new Set(["detail-1", "detail-2"]));
  });

  // 折りたたみがオフの場合は、指定と記録によらず開く（正常系）
  test("decorate_markdown_when_fold_off", () => {
    // 準備
    const root = bodyOf(`<h2 data-heading="記録" ${CLOSED}>記録</h2><p>記録の段落</p>`);
    const { memory, write } = fakeMemory({ 記録: { open: false, marker: "closed" } });
    // 実行
    decorateMarkdown({ root, display: { fold: false }, memory });
    // 検証
    expect(root.querySelector("button.md-fold")).toBeNull();
    expect(root.querySelector("p")?.closest("[hidden]")).toBeNull();
    expect(write).not.toHaveBeenCalled();
  });

  // 描いた直後の開閉ではスクロールの領域に知らせず、開閉を変えた時だけ知らせる（正常系）
  test("decorate_markdown_when_in_scroll_area", () => {
    // 準備
    const panel = document.createElement("div");
    panel.className = "panel-body";
    const root = bodyOf(`<h2 ${CLOSED}>記録</h2><p>記録の段落</p>`, "<h2>概要</h2><p>概要の段落</p>");
    panel.append(root);
    const onScroll = vi.fn();
    panel.addEventListener("scroll", onScroll);
    // 実行・検証（描いた直後）
    decorateMarkdown({ root });
    expect(onScroll).not.toHaveBeenCalled();
    // 実行・検証（開いた後）
    root.querySelector<HTMLButtonElement>("button.md-fold")?.click();
    expect(onScroll).toHaveBeenCalledTimes(1);
  });
});
