import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { TERM_TIP_ID } from "@/shared/core/body-links";
import { focusReturned } from "@/shared/core/focus-targets";
import { watchFonts } from "@/shared/core/font-load";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { applyHighlight, attachTermTips, hasOpenTip, hideTermTip, scrollToHeading, type TermTipSources } from "@/shared/core/term-tips";

vi.mock("@/shared/core/font-load", () => ({ watchFonts: vi.fn(() => () => undefined) }));

/** 検討事項 D-3 と用語 G-1 だけを持つ記録 */
const DATA = {
  decisions: [{ id: "D-3", title: "保存先の決め方", status: "未決定" }],
  tasks: [],
  research: [],
  docs: [],
  terms: [{ id: "G-1", title: "ワークスペース", meaning: "記録を置くフォルダ" }],
  notes: [],
  logs: [],
  derived: { ready: [] },
} as unknown as MindmapData;

/** 文書へポインターのイベントを送信する（jsdom は PointerEvent を持たないため、pointerType を持つ Event を作る） */
const pointerDown = ({ target, pointerType }: { target: Element; pointerType: "touch" | "mouse" }): void => {
  const event = new Event("pointerdown", { bubbles: true });
  Object.defineProperty(event, "pointerType", { value: pointerType });
  target.dispatchEvent(event);
};

/** 本文に D-3 の ID のリンクと G-1 の用語のマーカーを描き、ツールチップを付ける。G-1 のマーカーには移動のリスナーを付ける */
const setUp = (): { root: HTMLElement; idref: HTMLElement; term: HTMLElement; navigate: ReturnType<typeof vi.fn> } => {
  const root = document.createElement("div");
  root.innerHTML = '<p><a class="idref" href="#id=D-3" data-id="D-3">D-3</a> と <a class="term" href="#id=G-1" data-id="G-1">ワークスペース</a></p>';
  document.body.append(root);
  attachTermTips({ root, latest: () => ({ index: buildIndex(DATA), threads: null }), onOpen: vi.fn() });
  const term = root.querySelector<HTMLElement>("a.term");
  const idref = root.querySelector<HTMLElement>("a.idref");
  if (term === null || idref === null) throw new Error("本文のリンクが描かれていない");
  const navigate = vi.fn();
  term.addEventListener("click", (event) => {
    event.preventDefault();
    navigate();
  });
  return { root, idref, term, navigate };
};

/** 本文に 1 つのマーカーと、その後ろのリンクを描き、ツールチップを付ける */
const setUpMark = (html: string): { mark: HTMLElement; next: HTMLElement } => {
  const root = document.createElement("div");
  root.className = "md";
  root.innerHTML = `<p>${html} と <a href="#next">次のリンク</a></p>`;
  document.body.append(root);
  attachTermTips({ root, latest: () => ({ index: buildIndex(DATA), threads: () => ({ title: "保存先のスレッド", posts: [], status: "open" }) }), onOpen: vi.fn() });
  const [mark, next] = root.querySelectorAll<HTMLElement>("a");
  if (mark === undefined || next === undefined) throw new Error("本文のリンクが描かれていない");
  pointerDown({ target: root, pointerType: "mouse" });
  return { mark, next };
};

/** ツールチップの中身の高さと、見えている高さを決める（jsdom はレイアウトを持たない） */
const stubTipHeight = ({ overflow }: { overflow: boolean }): void => {
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(overflow ? 743 : 100);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(overflow ? 358 : 100);
};

/** 用語 2 件に一致したマーカーと D-3 の ID のリンクを描き、ツールチップを付ける */
const setUpMulti = (): { mark: HTMLElement; idref: HTMLElement } => {
  const root = document.createElement("div");
  root.innerHTML = '<p><a class="term" href="#id=G-1" data-id="G-1 G-2">ワークスペース</a> と <a class="idref" href="#id=D-3" data-id="D-3">D-3</a></p>';
  document.body.append(root);
  const data: MindmapData = { ...DATA, terms: [...DATA.terms, { id: "G-2", title: "ワークスペース", meaning: "作業の場所", created: "2026-11-01", updated: "2026-11-01" }] };
  const index = buildIndex(data);
  attachTermTips({ root, latest: () => ({ index, threads: null }), onOpen: vi.fn() });
  const mark = root.querySelector<HTMLElement>("a.term");
  const idref = root.querySelector<HTMLElement>("a.idref");
  if (mark === null || idref === null) throw new Error("本文のリンクが描かれていない");
  pointerDown({ target: root, pointerType: "mouse" });
  return { mark, idref };
};

/** 出しているツールチップ */
const tipOf = (): HTMLElement => {
  const tip = document.getElementById(TERM_TIP_ID);
  if (tip === null) throw new Error("ツールチップが出ていない");
  return tip;
};

/** ツールチップの中の最初のリンク */
const tipLink = (): HTMLElement => {
  const link = tipOf().querySelector<HTMLElement>("a[href]");
  if (link === null) throw new Error("ツールチップにリンクが無い");
  return link;
};

/** ポインターのイベントを送信する（`mouseleave` は伝わらない） */
const pointer = ({ target, type }: { target: Element; type: "mouseover" | "mouseout" | "mouseleave" }): void => {
  target.dispatchEvent(new Event(type, { bubbles: type !== "mouseleave" }));
};

/** ポインターが離れてから隠すまでの待ちより長く、時間を進める */
const waitHide = (): void => { vi.advanceTimersByTime(200); };

/** jsdom が判定できない疑似クラスの、テストごとの判定（`:focus-visible`・`:hover`） */
const pseudoClasses = new Map<string, (element: Element) => boolean>();

/** ツールチップが開いているか */
const tipOpen = (): boolean => document.getElementById(TERM_TIP_ID)?.hasAttribute("data-test-open") === true;

describe("attachTermTips", () => {
  beforeEach(() => {
    // jsdom は popover を開かないため、開いた状態を属性で持つ
    vi.spyOn(HTMLElement.prototype, "showPopover").mockImplementation(function (this: HTMLElement) {
      this.setAttribute("data-test-open", "");
    });
    vi.spyOn(HTMLElement.prototype, "hidePopover").mockImplementation(function (this: HTMLElement) {
      this.removeAttribute("data-test-open");
    });
    // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
    const matches = Object.getOwnPropertyDescriptor(Element.prototype, "matches")?.value as (this: Element, selector: string) => boolean;
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
      const pseudo = pseudoClasses.get(selector);
      if (pseudo !== undefined) return pseudo(this);
      return selector === ":popover-open" ? this.hasAttribute("data-test-open") : matches.call(this, selector);
    });
  });

  afterEach(() => {
    hideTermTip(true);
    document.body.replaceChildren();
    pseudoClasses.clear();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  // 指で押した ID のリンクにツールチップを出さない（正常系）
  test("attach_term_tips_when_touch_id", () => {
    // 準備
    const { idref } = setUp();
    // 実行
    pointerDown({ target: idref, pointerType: "touch" });
    idref.dispatchEvent(new Event("mouseover", { bubbles: true }));
    idref.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    // 検証
    expect(tipOpen()).toBe(false);
  });

  // 閉じた処理が移したフォーカスではツールチップを出さない（正常系）
  test("attach_term_tips_when_focus_returned", () => {
    // 準備
    const { idref } = setUp();
    pointerDown({ target: idref, pointerType: "mouse" });
    // 実行
    focusReturned(idref);
    const afterReturned = tipOpen();
    idref.blur();
    idref.focus();
    // 検証
    expect(afterReturned).toBe(false);
    expect(tipOpen()).toBe(true);
  });

  // 指で押した用語のマーカーは 1 回目でツールチップ、2 回目で移る（正常系）
  test("attach_term_tips_when_touch_term", () => {
    // 準備
    const { term, navigate } = setUp();
    // 実行（1 回目）
    pointerDown({ target: term, pointerType: "touch" });
    term.click();
    // 検証（1 回目）
    expect(tipOpen()).toBe(true);
    expect(navigate).not.toHaveBeenCalled();
    // 実行（2 回目）
    pointerDown({ target: term, pointerType: "touch" });
    term.click();
    // 検証（2 回目）
    expect(tipOpen()).toBe(false);
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  // マウスでは今までどおり乗せると出し、1 回で移る（正常系）
  test("attach_term_tips_when_mouse", () => {
    // 準備
    const { idref, term, navigate } = setUp();
    // 実行
    pointerDown({ target: idref, pointerType: "mouse" });
    idref.dispatchEvent(new Event("mouseover", { bubbles: true }));
    const opened = tipOpen();
    term.click();
    // 検証
    expect(opened).toBe(true);
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  // ツールチップを閉じるとマーカーのツールチップへの参照を解除する（正常系）
  test("attach_term_tips_when_closed", () => {
    // 準備
    vi.useFakeTimers();
    const { idref } = setUp();
    // 実行（開く）
    pointerDown({ target: idref, pointerType: "mouse" });
    idref.dispatchEvent(new Event("mouseover", { bubbles: true }));
    const describedWhileOpen = idref.getAttribute("aria-describedby");
    // 実行（閉じる）
    idref.dispatchEvent(new Event("mouseout", { bubbles: true }));
    vi.runAllTimers();
    vi.useRealTimers();
    // 検証
    expect(describedWhileOpen).toBe(TERM_TIP_ID);
    expect(idref.hasAttribute("aria-describedby")).toBe(false);
    expect(document.getElementById(TERM_TIP_ID)).toBeNull();
  });

  // 付けた後に索引とスレッドが変わると、次のツールチップに今の値を出す（正常系）
  test.each([
    { name: "term", html: '<a class="term" href="#" data-id="G-1">ワークスペース</a>', before: ["記録を置くフォルダ"], after: ["変えた後の意味"] },
    { name: "item", html: '<a class="idref" href="#" data-id="D-3">D-3</a>', before: ["保存先の決め方", "未決定"], after: ["変えた後の題", "決定済み"] },
    { name: "thread", html: '<a class="idref" href="#" data-thread="TH-1">TH-1</a>', before: ["前のスレッド", "オープン"], after: ["変えた後のスレッド", "クローズ"] },
  ])("attach_term_tips_when_index_changed ($name)", ({ html, before, after }) => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = `<p>${html}</p>`;
    document.body.append(root);
    const changed = {
      ...DATA,
      decisions: [{ id: "D-3", title: "変えた後の題", status: "決定済み" }],
      terms: [{ id: "G-1", title: "ワークスペース", meaning: "変えた後の意味" }],
    } as unknown as MindmapData;
    let sources: TermTipSources = { index: buildIndex(DATA), threads: () => ({ title: "前のスレッド", posts: [], status: "open" }) };
    attachTermTips({ root, latest: () => sources, onOpen: vi.fn() });
    const mark = root.querySelector("a");
    if (mark === null) throw new Error("本文のリンクが描かれていない");
    pointerDown({ target: mark, pointerType: "mouse" });
    const hoveredText = (): string => {
      mark.dispatchEvent(new Event("mouseover", { bubbles: true }));
      const text = document.getElementById(TERM_TIP_ID)?.textContent ?? "";
      hideTermTip(true);
      return text;
    };
    const textBefore = hoveredText();
    // 実行
    sources = { index: buildIndex(changed), threads: () => ({ title: "変えた後のスレッド", posts: [], status: "closed" }) };
    const textAfter = hoveredText();
    // 検証
    for (const text of before) expect(textBefore).toContain(text);
    for (const text of after) expect(textAfter).toContain(text);
  });

  // 中身が収まらない場合のみ、ツールチップをフォーカスできる領域にする（正常系）
  test.each([
    { name: "term_fit", html: '<a class="term" href="#" data-id="G-1">ワークスペース</a>', overflow: false, title: null },
    { name: "term_overflow", html: '<a class="term" href="#" data-id="G-1">ワークスペース</a>', overflow: true, title: "ワークスペース" },
    { name: "item_fit", html: '<a class="idref" href="#" data-id="D-3">D-3</a>', overflow: false, title: null },
    { name: "item_overflow", html: '<a class="idref" href="#" data-id="D-3">D-3</a>', overflow: true, title: "保存先の決め方" },
    { name: "thread_fit", html: '<a class="idref" href="#" data-thread="TH-1">TH-1</a>', overflow: false, title: null },
    { name: "thread_overflow", html: '<a class="idref" href="#" data-thread="TH-1">TH-1</a>', overflow: true, title: "保存先のスレッド" },
  ])("attach_term_tips_when_overflow ($name)", ({ html, overflow, title }) => {
    // 準備
    stubTipHeight({ overflow });
    const { mark } = setUpMark(html);
    // 実行（開く）
    mark.focus();
    const tip = document.getElementById(TERM_TIP_ID);
    const opened = { role: tip?.getAttribute("role"), tabindex: tip?.getAttribute("tabindex"), label: tip?.getAttribute("aria-label"), describedby: mark.getAttribute("aria-describedby"), details: mark.getAttribute("aria-details") };
    // 実行（閉じる）
    hideTermTip(true);
    // 検証
    expect(opened).toEqual(
      overflow
        ? { role: "region", tabindex: "0", label: title, describedby: null, details: TERM_TIP_ID }
        : { role: "tooltip", tabindex: null, label: null, describedby: TERM_TIP_ID, details: null },
    );
    expect(mark).not.toHaveAttribute("aria-describedby");
    expect(mark).not.toHaveAttribute("aria-details");
  });

  // 中身が収まらないツールチップへ Tab で出入りする（正常系）
  test.each([
    { name: "tab", keys: "{Tab}", focused: "tip", kept: true },
    { name: "tab_twice", keys: "{Tab}{Tab}", focused: "next", kept: false },
    { name: "shift_tab", keys: "{Tab}{Shift>}{Tab}{/Shift}", focused: "mark", kept: true },
    { name: "escape", keys: "{Tab}{Escape}", focused: "mark", kept: false },
  ])("attach_term_tips_when_overflow_tab ($name)", async ({ keys, focused, kept }) => {
    // 準備
    const user = userEvent.setup();
    stubTipHeight({ overflow: true });
    const { mark, next } = setUpMark('<a class="term" href="#" data-id="G-1">ワークスペース</a>');
    mark.focus();
    // 実行
    await user.keyboard(keys);
    // 検証
    const places = new Map<Element | null, string>([[document.getElementById(TERM_TIP_ID), "tip"], [mark, "mark"], [next, "next"]]);
    expect(places.get(document.activeElement)).toBe(focused);
    expect(tipOpen()).toBe(kept);
  });

  // 中身が収まる場合は、Tab の移動を変えない（正常系）
  test("attach_term_tips_when_fit_tab", () => {
    // 準備
    stubTipHeight({ overflow: false });
    const { mark } = setUpMark('<a class="term" href="#" data-id="G-1">ワークスペース</a>');
    mark.focus();
    const event = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
    // 実行
    mark.dispatchEvent(event);
    // 検証
    expect(tipOpen()).toBe(true);
    expect(event.defaultPrevented).toBe(false);
  });

  // ボタンのツールチップが Esc を受ける間は、本文のマーカーのツールチップを閉じない（正常系）
  test.each([
    { name: "own", escape: "own", kept: true },
    { name: "through", escape: null, kept: false },
  ])("attach_term_tips_when_button_tooltip ($name)", ({ escape, kept }) => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<p><a class="term" href="#id=G-1" data-id="G-1 G-2">ワークスペース</a></p>';
    const layer = document.createElement("div");
    layer.setAttribute("data-tooltip-layer", "");
    if (escape !== null) layer.setAttribute("data-escape", escape);
    document.body.append(root, layer);
    const data: MindmapData = { ...DATA, terms: [...DATA.terms, { id: "G-2", title: "ワークスペース", meaning: "作業の場所", created: "2026-11-01", updated: "2026-11-01" }] };
    const index = buildIndex(data);
    attachTermTips({ root, latest: () => ({ index, threads: null }), onOpen: vi.fn() });
    pointerDown({ target: root, pointerType: "mouse" });
    root.querySelector<HTMLElement>("a.term")?.click();
    expect(tipOpen()).toBe(true);
    const press = (): KeyboardEvent => {
      const event = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
      document.body.dispatchEvent(event);
      return event;
    };
    // 実行
    const event = press();
    // 検証
    expect(tipOpen()).toBe(kept);
    expect(event.defaultPrevented).toBe(!kept);
    // 実行（ボタンのツールチップが消えた後）
    layer.removeAttribute("data-escape");
    press();
    // 検証
    expect(tipOpen()).toBe(false);
  });

  // キーボードのフォーカスがある間は、ポインターが離れても閉じない（正常系）
  test.each<{ name: string; run: (mark: HTMLElement) => void }>([
    { name: "mark", run: (mark) => { mark.focus(); pointer({ target: mark, type: "mouseout" }); } },
    { name: "link_mark_left", run: (mark) => { mark.focus(); tipLink().focus(); pointer({ target: mark, type: "mouseout" }); } },
    { name: "link_tip_left", run: (mark) => { mark.focus(); tipLink().focus(); pointer({ target: tipOf(), type: "mouseleave" }); } },
    {
      name: "focused_while_waiting",
      run: (mark) => {
        pointer({ target: mark, type: "mouseover" });
        pointer({ target: mark, type: "mouseout" });
        vi.advanceTimersByTime(100);
        mark.focus();
      },
    },
  ])("attach_term_tips_when_keyboard_focus_pointer_left ($name)", ({ run }) => {
    // 準備
    vi.useFakeTimers();
    pseudoClasses.set(":focus-visible", () => true);
    const { mark } = setUpMulti();
    // 実行
    run(mark);
    const focused = document.activeElement;
    waitHide();
    // 検証
    expect(tipOpen()).toBe(true);
    expect(focused).not.toBe(document.body);
    expect(document.activeElement).toBe(focused);
  });

  // キーボードのフォーカスがある間は、別のマーカーに乗せても差し替えない（正常系）
  test("attach_term_tips_when_keyboard_focus_other_mark_hovered", () => {
    // 準備
    pseudoClasses.set(":focus-visible", () => true);
    const { mark, idref } = setUpMulti();
    mark.focus();
    const tip = tipOf();
    const link = tipLink();
    link.focus();
    // 実行
    pointer({ target: idref, type: "mouseover" });
    // 検証
    expect(document.getElementById(TERM_TIP_ID)).toBe(tip);
    expect(tipOpen()).toBe(true);
    expect(document.activeElement).toBe(link);
  });

  // Esc で閉じた後にポインターで表示すると、離れた場合に閉じる（正常系）
  test("attach_term_tips_when_hovered_after_escape", () => {
    // 準備
    vi.useFakeTimers();
    pseudoClasses.set(":focus-visible", () => true);
    const { mark } = setUpMulti();
    mark.focus();
    mark.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    const closedByEscape = !tipOpen();
    // 実行
    pointer({ target: mark, type: "mouseover" });
    const opened = tipOpen();
    pointer({ target: mark, type: "mouseout" });
    waitHide();
    // 検証
    expect(closedByEscape).toBe(true);
    expect(opened).toBe(true);
    expect(tipOpen()).toBe(false);
    expect(document.activeElement).toBe(mark);
  });

  // ポインターの押下で移ったフォーカスでは、離れた場合に閉じる（正常系）
  test("attach_term_tips_when_pointer_focus_left", () => {
    // 準備
    vi.useFakeTimers();
    stubTipHeight({ overflow: true });
    pseudoClasses.set(":focus-visible", () => false);
    const { mark } = setUpMark('<a class="term" href="#" data-id="G-1">ワークスペース</a>');
    pointer({ target: mark, type: "mouseover" });
    const tip = tipOf();
    tip.focus();
    const focused = document.activeElement;
    // 実行
    pointer({ target: tip, type: "mouseleave" });
    waitHide();
    // 検証
    expect(focused).toBe(tip);
    expect(tipOpen()).toBe(false);
  });

  // 中のフォーカスが行き先の無いまま失われた場合は、ポインターが乗っていなければ閉じる（正常系）
  test.each([
    { name: "pointer_outside", hovered: false, lost: true, keptBeforeLeave: false },
    { name: "pointer_on_tip", hovered: true, lost: true, keptBeforeLeave: true },
    { name: "window_switched", hovered: false, lost: false, keptBeforeLeave: true },
  ])("attach_term_tips_when_focus_lost ($name)", ({ hovered, lost, keptBeforeLeave }) => {
    // 準備
    vi.useFakeTimers();
    pseudoClasses.set(":focus-visible", () => true);
    pseudoClasses.set(":hover", (element) => hovered && element.id === TERM_TIP_ID);
    const { mark } = setUpMulti();
    mark.focus();
    const link = tipLink();
    link.focus();
    // 実行
    if (lost) link.blur();
    else link.dispatchEvent(new FocusEvent("focusout", { bubbles: true, relatedTarget: null }));
    waitHide();
    // 検証
    expect(tipOpen()).toBe(keptBeforeLeave);
    if (!hovered) return;
    // 実行（ツールチップから離れる）
    pointer({ target: tipOf(), type: "mouseleave" });
    waitHide();
    // 検証
    expect(tipOpen()).toBe(false);
  });

  // キーボードのフォーカスで表示中のマーカーを指で押すと、移らずに押して残す（正常系）
  test("attach_term_tips_when_touch_after_keyboard_focus", () => {
    // 準備
    pseudoClasses.set(":focus-visible", () => true);
    const { root, term, navigate } = setUp();
    pointerDown({ target: root, pointerType: "mouse" });
    term.focus();
    const openedByFocus = tipOpen();
    // 実行（1 回目）
    pointerDown({ target: term, pointerType: "touch" });
    term.click();
    // 検証（1 回目）
    expect(openedByFocus).toBe(true);
    expect(tipOpen()).toBe(true);
    expect(navigate).not.toHaveBeenCalled();
    // 実行（2 回目）
    pointerDown({ target: term, pointerType: "touch" });
    term.click();
    // 検証（2 回目）
    expect(tipOpen()).toBe(false);
    expect(navigate).toHaveBeenCalledTimes(1);
  });
});

describe("hasOpenTip", () => {
  afterEach(() => {
    hideTermTip(true);
    document.body.replaceChildren();
  });

  // 開いているマーカーが中にあるときだけ真を返却する（正常系）
  test.each([
    { name: "before_open", open: false, close: false, inside: true, expected: false },
    { name: "open", open: true, close: false, inside: true, expected: true },
    { name: "open_outside", open: true, close: false, inside: false, expected: false },
    { name: "closed", open: true, close: true, inside: true, expected: false },
  ])("has_open_tip（$name）", ({ open, close, inside, expected }) => {
    // 準備
    const { root, idref } = setUp();
    const other = document.createElement("div");
    document.body.append(other);
    pointerDown({ target: other, pointerType: "mouse" });
    if (open) idref.dispatchEvent(new Event("mouseover", { bubbles: true }));
    if (close) hideTermTip(true);
    // 実行・検証
    expect(hasOpenTip(inside ? root : other)).toBe(expected);
  });
});

describe("attachTermTips fonts", () => {
  afterEach(() => {
    hideTermTip(true);
    document.body.replaceChildren();
    vi.restoreAllMocks();
  });

  // 開いている間に書体が適用されたらマーカーの位置に合わせ直し、閉じた後は動かさずに監視を終える（正常系）
  test("term_tips_when_fonts_applied", () => {
    // 準備
    const stop = vi.fn();
    vi.mocked(watchFonts).mockClear().mockReturnValue(stop);
    const matches = Element.prototype.matches;
    let open = true;
    // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
      return selector === ":popover-open" ? open : matches.call(this, selector);
    });
    const { idref } = setUp();
    let left = 40;
    vi.spyOn(idref, "getBoundingClientRect").mockImplementation(() => ({ left, top: 300, bottom: 320 }) as DOMRect);
    idref.dispatchEvent(new Event("mouseover", { bubbles: true }));
    const tip = document.getElementById(TERM_TIP_ID);
    const applied = vi.mocked(watchFonts).mock.calls[0]?.[0];
    // 実行
    applied?.();
    const before = tip?.style.left;
    left = 90;
    applied?.();
    const moved = tip?.style.left;
    open = false;
    left = 200;
    applied?.();
    // 検証
    expect([before, moved, tip?.style.left]).toEqual(["40px", "90px", "90px"]);
    expect(stop).toHaveBeenCalled();
  });
});

describe("applyHighlight", () => {
  beforeEach(() => {
    // jsdom は scrollIntoView を持たないため、何もしない関数にする
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    document.body.replaceChildren();
    vi.restoreAllMocks();
  });

  /** `.loc-hit` を持つ要素の ID の並び */
  const hits = (root: HTMLElement): string[] => [...root.querySelectorAll(".loc-hit")].map((element) => element.id);

  // 本文の箇所のブロックを示す（正常系）
  test("apply_highlight", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div class="md"><p id="p1">前の文。</p><p id="p2">言い換えたい文</p></div>';
    document.body.append(root);
    // 実行
    applyHighlight({ root, loc: { kind: "body", quote: "言い換えたい文", prefix: "前の文。", suffix: "" } });
    // 検証
    expect(hits(root)).toEqual(["p2"]);
  });

  // 値の箇所はキーの要素の中で探す（正常系）
  test("apply_highlight_when_value", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div data-key="title"><p id="title">同じ文</p></div><div data-key="lead"><p id="lead">同じ文</p></div>';
    document.body.append(root);
    // 実行
    applyHighlight({ root, loc: { kind: "value", key: "lead", quote: "同じ文", prefix: "", suffix: "" } });
    // 検証
    expect(hits(root)).toEqual(["lead"]);
  });

  // 見つからない箇所は示さない（正常系）
  test("apply_highlight_when_missing", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div class="md"><p id="p1">前の文。</p></div>';
    document.body.append(root);
    // 実行
    applyHighlight({ root, loc: { kind: "body", quote: "本文に無い文", prefix: "", suffix: "" } });
    // 検証
    expect(hits(root)).toEqual([]);
  });

  // 戻り値の関数で示した箇所を元に戻す（正常系）
  test("apply_highlight_when_cleared", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div class="md"><p id="p1">1 つ目の文</p><p id="p2">2 つ目の文</p></div>';
    document.body.append(root);
    const clear = applyHighlight({ root, loc: { kind: "body", quote: "1 つ目の文", prefix: "", suffix: "" } });
    // 実行
    clear();
    applyHighlight({ root, loc: { kind: "body", quote: "2 つ目の文", prefix: "", suffix: "" } });
    // 検証
    expect(hits(root)).toEqual(["p2"]);
  });
});

describe("scrollToHeading", () => {
  /** 範囲の差分の変更前と変更後に、同じ名前の見出しを持つ本文 */
  const RANGE = '<div class="html-diff-range"><div data-range-view="before"><h2 id="before" data-heading="目的">目的</h2></div><div data-range-view="after"><h2 id="after" data-heading="目的">目的</h2></div></div>';

  afterEach(() => {
    vi.restoreAllMocks();
  });

  // 表示している見出しか、範囲の差分へスクロールする（正常系）
  test.each([
    { name: "rendered", html: '<h2 id="plain" data-heading="目的">目的</h2>', rendered: "#plain", target: "#plain", expected: true },
    { name: "after_view", html: RANGE, rendered: "#after", target: "#after", expected: true },
    { name: "hidden", html: RANGE, rendered: "#none", target: ".html-diff-range", expected: true },
    { name: "missing", html: '<h2 id="plain" data-heading="付録">付録</h2>', rendered: "#plain", target: "#none", expected: false },
  ])("scroll_to_heading ($name)", ({ html, rendered, target, expected }) => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = html;
    Element.prototype.scrollIntoView = () => {};
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    vi.spyOn(Element.prototype, "getClientRects").mockImplementation(function rects(this: Element) {
      return (this.matches(rendered) ? [{}] : []) as unknown as DOMRectList;
    });
    // 実行
    const result = scrollToHeading({ root, slug: "目的" });
    // 検証
    expect(result).toBe(expected);
    expect(scroll.mock.contexts).toEqual([...root.querySelectorAll(target)]);
    expect(scroll.mock.calls).toEqual([...root.querySelectorAll(target)].map(() => [{ block: "start" }]));
  });
});
