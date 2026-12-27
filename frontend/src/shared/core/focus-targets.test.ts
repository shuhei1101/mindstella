import { afterEach, describe, expect, test } from "vitest";

import { addItemButton, claudeMdOpener, focusReturned, isReturnedFocus, leftPanelHeading, listedItem, markFocusReturned, openerButton, raisedPanelHeading } from "@/shared/core/focus-targets";

afterEach(() => {
  document.body.replaceChildren();
});

/** 検索した要素の、期待する要素を指す属性（無ければ null） */
const markOf = (element: HTMLElement | null): string | null => (element === null ? null : element.getAttribute("data-expected"));

describe("openerButton", () => {
  // 種類に合うボタンを返却する（正常系）
  test.each([
    { name: "comments" as const, expected: "comments" },
    { name: "pending" as const, expected: null },
  ])("opener_button ($name)", ({ name, expected }) => {
    // 準備
    document.body.innerHTML = '<button data-focus="open:filter" data-expected="filter"></button><button data-focus="open:comments" data-expected="comments"></button>';
    // 実行と検証
    expect(markOf(openerButton(name))).toBe(expected);
  });
});

describe("leftPanelHeading", () => {
  // 左のパネルの見出しのみを返却する（正常系）
  test.each([
    { name: "panel", html: '<main><h2 data-expected="main"></h2></main><aside data-side-panel><h2 data-expected="panel"></h2></aside>', expected: "panel" },
    { name: "main_only", html: '<main><h2 data-expected="main"></h2></main>', expected: null },
  ])("left_panel_heading ($name)", ({ html, expected }) => {
    // 準備
    document.body.innerHTML = html;
    // 実行と検証
    expect(markOf(leftPanelHeading())).toBe(expected);
  });
});

describe("raisedPanelHeading", () => {
  // 前に出した右のパネルの見出しのみを返却する（正常系）
  test.each([
    { name: "raised", html: '<aside data-side-panel><h2 data-expected="left"></h2></aside><aside data-raised><h2 data-expected="title"></h2><h2 data-expected="body"></h2></aside>', expected: "title" },
    { name: "not_raised", html: '<aside data-side-panel><h2 data-expected="left"></h2></aside><aside><h2 data-expected="title"></h2></aside>', expected: null },
  ])("raised_panel_heading ($name)", ({ html, expected }) => {
    // 準備
    document.body.innerHTML = html;
    // 実行と検証
    expect(markOf(raisedPanelHeading())).toBe(expected);
  });
});

describe("addItemButton", () => {
  // 項目追加のボタンを返却する（正常系）
  test.each([
    { name: "shown", html: '<button data-focus="add-item" data-expected="add"></button>', expected: "add" },
    { name: "none", html: "<button></button>", expected: null },
  ])("add_item_button ($name)", ({ html, expected }) => {
    // 準備
    document.body.innerHTML = html;
    // 実行と検証
    expect(markOf(addItemButton())).toBe(expected);
  });
});

describe("listedItem", () => {
  // 表示形式ごとに、項目の行・カードを返却する（正常系）
  test.each([
    { name: "board", html: '<mdmark-view><div data-key="D-1" data-expected="card"></div></mdmark-view>', expected: "card" },
    { name: "table", html: '<table><tbody><tr data-id="D-1"><td><button data-id="D-1" data-expected="row"></button></td></tr></tbody></table>', expected: "row" },
    { name: "cards", html: '<div data-card="D-1"><button data-id="D-1" data-expected="title"></button></div>', expected: "title" },
    {
      name: "table_with_prerequisite",
      html: '<table><tbody><tr data-id="D-2"><td><button data-id="D-2"></button><button data-id="D-1" data-expected="prerequisite"></button></td></tr><tr data-id="D-1"><td><button data-id="D-1" data-expected="row"></button></td></tr></tbody></table>',
      expected: "row",
    },
    { name: "table_without_item", html: '<table><tbody><tr data-id="D-2"><td><button data-id="D-2"></button></td></tr></tbody></table>', expected: null },
  ])("listed_item ($name)", ({ html, expected }) => {
    // 準備
    document.body.innerHTML = html;
    // 実行と検証
    expect(markOf(listedItem("D-1"))).toBe(expected);
  });
});

describe("claudeMdOpener", () => {
  const TAB = '<button data-tab="claude-md" data-expected="tab"></button>';

  // 一覧の行を優先し、無ければタブを返却する（正常系）
  test.each([
    { name: "row", html: `${TAB}<button data-claude-md="workspace"></button><button data-claude-md="local" data-expected="row"></button>`, expected: "row" },
    { name: "tab", html: TAB, expected: "tab" },
    { name: "none", html: "<button></button>", expected: null },
  ])("claude_md_opener ($name)", ({ html, expected }) => {
    // 準備
    document.body.innerHTML = html;
    // 実行と検証
    expect(markOf(claudeMdOpener("local"))).toBe(expected);
  });
});

describe("focusReturned", () => {
  // 移した要素を、フォーカスが離れるまで記録する（正常系）
  test("focus_returned", () => {
    // 準備
    const first = document.createElement("button");
    const second = document.createElement("button");
    document.body.append(first, second);
    const duringFocus: boolean[] = [];
    first.addEventListener("focusin", () => { duringFocus.push(isReturnedFocus(first)); });
    // 実行
    const received = focusReturned(first);
    const afterReturned = isReturnedFocus(first);
    const focused = document.activeElement;
    second.focus();
    const afterMoved = isReturnedFocus(first);
    first.focus();
    // 検証
    expect(received).toBe(true);
    expect(focused).toBe(first);
    expect(afterReturned).toBe(true);
    expect(afterMoved).toBe(false);
    expect(duringFocus).toEqual([true, false]);
  });

  // フォーカスを受けない要素を記録しない（正常系）
  test("focus_returned_when_not_focusable", () => {
    // 準備
    const removed = document.createElement("button");
    // 実行
    const received = focusReturned(removed);
    // 検証
    expect(received).toBe(false);
    expect(isReturnedFocus(removed)).toBe(false);
  });
});

describe("markFocusReturned", () => {
  // フォーカス中の要素を、離れるまで記録する（正常系）
  test("mark_focus_returned", () => {
    // 準備
    const first = document.createElement("button");
    const second = document.createElement("button");
    document.body.append(first, second);
    first.focus();
    // 実行
    markFocusReturned();
    const afterMarked = isReturnedFocus(first);
    second.focus();
    first.focus();
    // 検証
    expect(afterMarked).toBe(true);
    expect(isReturnedFocus(first)).toBe(false);
  });

  // フォーカスがどの要素にも無ければ記録しない（正常系）
  test("mark_focus_returned (body)", () => {
    // 準備
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    // 実行
    markFocusReturned();
    // 検証
    expect(isReturnedFocus(document.body)).toBe(false);
  });
});
