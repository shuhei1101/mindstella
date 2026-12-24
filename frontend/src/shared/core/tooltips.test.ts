import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { placeTooltip, watchTooltips } from "@/shared/core/tooltips";

/** ポインターのイベントを送信する（jsdom は PointerEvent を持たないため、使用する値を持つ Event を作る） */
const pointer = ({ type, target, init = {} }: { type: string; target: Element; init?: { x?: number; y?: number; pointerType?: string; buttons?: number } }): void => {
  const event = new Event(type, { bubbles: type !== "pointerleave" });
  const { x = 1, y = 1, pointerType = "mouse", buttons = 0 } = init;
  Object.defineProperties(event, { pointerType: { value: pointerType }, buttons: { value: buttons }, clientX: { value: x }, clientY: { value: y } });
  target.dispatchEvent(event);
};

const focus = ({ type, target }: { type: "focusin" | "focusout"; target: Element }): void => {
  target.dispatchEvent(new FocusEvent(type, { bubbles: true }));
};

const press = ({ target, init }: { target: Element; init: KeyboardEventInit }): KeyboardEvent => {
  const event = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init });
  target.dispatchEvent(event);
  return event;
};

/** キーを離す */
const release = (key: string): void => {
  document.body.dispatchEvent(new KeyboardEvent("keyup", { key, bubbles: true }));
};

/** Tab で `target` へフォーカスを移す */
const tabTo = (target: Element): void => {
  press({ target: document.body, init: { key: "Tab" } });
  focus({ type: "focusin", target });
};

/** `data-tooltip` を持つボタンを作って文書に配置する */
const addButton = ({ label, attributes = {} }: { label: string; attributes?: Record<string, string> }): HTMLButtonElement => {
  const button = document.createElement("button");
  button.setAttribute("data-tooltip", label);
  for (const [name, value] of Object.entries(attributes)) button.setAttribute(name, value);
  button.append(document.createElement("i"));
  document.body.append(button);
  return button;
};

const rect = ({ left, top, width, height }: { left: number; top: number; width: number; height: number }) => () => new DOMRect(left, top, width, height);

let layer: HTMLElement;
let text: HTMLElement;
let button: HTMLButtonElement;
let show: ReturnType<typeof vi.fn>;
let hide: ReturnType<typeof vi.fn>;
let hit: Element | null;
let focusVisible: boolean;
let stop: (() => void) | undefined;

beforeEach(() => {
  layer = document.createElement("div");
  text = document.createElement("span");
  layer.append(text);
  document.body.append(layer);
  button = addButton({ label: "名前" });
  show = vi.fn();
  hide = vi.fn();
  layer.showPopover = show as () => void;
  layer.hidePopover = hide as () => void;
  hit = null;
  // jsdom は配置を持たないため、既定ではその位置にボタンがあることにする
  document.elementFromPoint = () => hit ?? document.querySelector("button");
  focusVisible = true;
  // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
  const matches = Object.getOwnPropertyDescriptor(Element.prototype, "matches")?.value as (this: Element, selector: string) => boolean;
  vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
    return selector === ":focus-visible" ? focusVisible : matches.call(this, selector);
  });
  vi.useFakeTimers();
  stop = undefined;
});

afterEach(() => {
  stop?.();
  vi.useRealTimers();
  vi.restoreAllMocks();
  Reflect.deleteProperty(document, "elementFromPoint");
  document.body.replaceChildren();
});

/** 出しているか */
const isShown = (): boolean => show.mock.calls.length > hide.mock.calls.length;

/** ホバーで出す */
const hoverShown = (): void => {
  pointer({ type: "pointermove", target: button });
  pointer({ type: "pointerover", target: button });
  vi.advanceTimersByTime(500);
};

describe("placeTooltip", () => {
  // 出す側と左右の位置を決める（正常系）
  test.each([
    { name: "middle", side: null, left: 480, top: 400, expected: { left: "470px", top: "440px" } },
    { name: "bottom", side: null, left: 480, top: 760, expected: { left: "470px", top: "730px" } },
    { name: "top_side", side: "top", left: 480, top: 400, expected: { left: "470px", top: "370px" } },
    { name: "top_side_at_top", side: "top", left: 480, top: 0, expected: { left: "470px", top: "40px" } },
    { name: "left_edge", side: null, left: 0, top: 400, expected: { left: "8px", top: "440px" } },
    { name: "right_edge", side: null, left: 960, top: 400, expected: { left: "892px", top: "440px" } },
  ])("place_tooltip ($name)", ({ side, left, top, expected }) => {
    // 準備
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(1000);
    vi.spyOn(document.documentElement, "clientHeight", "get").mockReturnValue(800);
    if (side !== null) button.setAttribute("data-tooltip-side", side);
    button.getBoundingClientRect = rect({ left, top, width: 80, height: 40 });
    layer.getBoundingClientRect = rect({ left: 0, top: 0, width: 100, height: 30 });
    // 実行
    placeTooltip({ layer, anchor: button });
    // 検証
    expect({ left: layer.style.left, top: layer.style.top }).toEqual(expected);
  });
});

describe("watchTooltips", () => {
  // 500 ミリ秒の後に出す（正常系）
  test("watch_tooltips_when_hovered", () => {
    // 準備
    stop = watchTooltips({ layer, text });
    // 実行
    pointer({ type: "pointerover", target: button });
    vi.advanceTimersByTime(499);
    const before = show.mock.calls.length;
    vi.advanceTimersByTime(1);
    // 検証
    expect(before).toBe(0);
    expect(show).toHaveBeenCalledTimes(1);
    expect(text.textContent).toBe("名前");
  });

  // 出さない条件（正常系）
  test.each([
    { name: "touch", act: () => { pointer({ type: "pointerover", target: button, init: { pointerType: "touch" } }); } },
    { name: "button_pressed", act: () => { pointer({ type: "pointerover", target: button, init: { buttons: 1 } }); } },
    { name: "empty", act: () => { button.setAttribute("data-tooltip", ""); pointer({ type: "pointerover", target: button }); } },
    { name: "left_early", act: () => { pointer({ type: "pointerover", target: button }); vi.advanceTimersByTime(499); pointer({ type: "pointerover", target: document.body }); } },
  ])("watch_tooltips_when_not_shown ($name)", ({ act }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    // 実行
    act();
    vi.advanceTimersByTime(500);
    // 検証
    expect(show).not.toHaveBeenCalled();
  });

  // ツールチップの上では残し、離れたら消す（正常系）
  test.each([
    { name: "layer", target: () => text, hidden: 0 },
    { name: "outside", target: () => document.body, hidden: 1 },
  ])("watch_tooltips_when_pointer_left ($name)", ({ target, hidden }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    hoverShown();
    // 実行
    pointer({ type: "pointerover", target: target() });
    // 検証
    expect(hide).toHaveBeenCalledTimes(hidden);
  });

  // 画面の外へ出たら、ホバーで出したツールチップと待ちを解除する（正常系）
  test.each([
    { name: "shown", act: () => { hoverShown(); pointer({ type: "pointerleave", target: document.documentElement }); }, shown: false, times: 1 },
    { name: "waiting", act: () => { pointer({ type: "pointerover", target: button }); vi.advanceTimersByTime(499); pointer({ type: "pointerleave", target: document.documentElement }); }, shown: false, times: 0 },
    { name: "focused", act: () => { tabTo(button); pointer({ type: "pointerleave", target: document.documentElement }); }, shown: true, times: 1 },
    { name: "inside", act: () => { hoverShown(); pointer({ type: "pointerleave", target: button }); }, shown: true, times: 1 },
    { name: "returned", act: () => { hoverShown(); pointer({ type: "pointerleave", target: document.documentElement }); pointer({ type: "pointerover", target: button }); }, shown: true, times: 2 },
  ])("watch_tooltips_when_pointer_left_screen ($name)", ({ act, shown, times }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    // 実行
    act();
    vi.advanceTimersByTime(500);
    // 検証
    expect(isShown()).toBe(shown);
    expect(show).toHaveBeenCalledTimes(times);
  });

  // キーボードのフォーカスですぐに出す（正常系）
  test.each([
    { name: "visible", visible: true, shown: 1 },
    { name: "not_visible", visible: false, shown: 0 },
  ])("watch_tooltips_when_focused ($name)", ({ visible, shown }) => {
    // 準備
    focusVisible = visible;
    stop = watchTooltips({ layer, text });
    // 実行
    tabTo(button);
    const onFocus = show.mock.calls.length;
    focus({ type: "focusout", target: button });
    // 検証
    expect(onFocus).toBe(shown);
    expect(hide).toHaveBeenCalledTimes(shown);
  });

  // 処理が移したフォーカスでは出さない（正常系）
  test.each([
    { name: "no_key", act: () => undefined },
    { name: "enter", act: () => { press({ target: document.body, init: { key: "Enter" } }); } },
    { name: "space", act: () => { press({ target: document.body, init: { key: " " } }); } },
    { name: "pointer_after_tab", act: () => { press({ target: document.body, init: { key: "Tab" } }); pointer({ type: "pointerdown", target: document.body }); } },
  ])("watch_tooltips_when_focus_moved_by_script ($name)", ({ act }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    act();
    // 実行
    focus({ type: "focusin", target: button });
    // 検証
    expect(show).not.toHaveBeenCalled();
  });

  // 枠の中から Tab で移ってきた場合は、Tab を離した時に出す（正常系）
  test.each([
    { name: "tab", act: () => { release("Tab"); }, times: 1 },
    { name: "enter", act: () => { release("Enter"); }, times: 0 },
    { name: "escape_before_release", act: () => { press({ target: button, init: { key: "Escape" } }); release("Tab"); }, times: 0 },
    { name: "moved_before_release", act: () => { focus({ type: "focusin", target: document.body }); release("Tab"); }, times: 0 },
  ])("watch_tooltips_when_tab_released ($name)", ({ act, times }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    focus({ type: "focusin", target: button });
    // 実行
    act();
    // 検証
    expect(show).toHaveBeenCalledTimes(times);
  });

  // 押したら消す（正常系）
  test("watch_tooltips_when_pressed", () => {
    // 準備
    stop = watchTooltips({ layer, text });
    hoverShown();
    // 実行
    pointer({ type: "pointerdown", target: button });
    // 検証
    expect(hide).toHaveBeenCalledTimes(1);
  });

  // Esc をほかへ伝えるかを、ボタンで分ける（正常系）
  test.each<{ name: string; attributes: Record<string, string>; inEntry: boolean; escape: string | null; passed: boolean }>([
    { name: "own", attributes: {}, inEntry: false, escape: "own", passed: false },
    { name: "keyshortcuts", attributes: { "aria-keyshortcuts": "Escape" }, inEntry: false, escape: null, passed: true },
    { name: "selection_entry", attributes: {}, inEntry: true, escape: null, passed: true },
  ])("watch_tooltips_when_escape ($name)", ({ attributes, inEntry, escape, passed }) => {
    // 準備
    const target = addButton({ label: "対象", attributes });
    if (inEntry) {
      const entry = document.createElement("div");
      entry.setAttribute("data-selection-entry", "");
      document.body.append(entry);
      entry.append(target);
    }
    const onButton = vi.fn();
    const onDocument = vi.fn();
    target.addEventListener("keydown", onButton);
    document.addEventListener("keydown", onDocument);
    stop = watchTooltips({ layer, text });
    tabTo(target);
    onDocument.mockClear();
    const whileShown = layer.getAttribute("data-escape");
    // 実行
    const event = press({ target, init: { key: "Escape" } });
    document.removeEventListener("keydown", onDocument);
    // 検証
    expect(whileShown).toBe(escape);
    expect(hide).toHaveBeenCalledTimes(1);
    expect(layer.hasAttribute("data-escape")).toBe(false);
    expect(event.defaultPrevented).toBe(!passed);
    expect(onButton).toHaveBeenCalledTimes(passed ? 1 : 0);
    expect(onDocument).toHaveBeenCalledTimes(passed ? 1 : 0);
  });

  // 変換中の Esc では消さない（正常系）
  test.each([
    { name: "is_composing", init: { isComposing: true } },
    { name: "key_code", init: { keyCode: 229 } },
  ])("watch_tooltips_when_composing ($name)", ({ init }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    tabTo(button);
    // 実行
    press({ target: button, init: { key: "Escape", ...init } });
    // 検証
    expect(hide).not.toHaveBeenCalled();
  });

  // Esc の直後は、戻ったフォーカスと静止したポインターで出さない（正常系）
  test.each([
    { name: "focus", act: () => { focus({ type: "focusin", target: button }); }, shown: false },
    { name: "focus_after_tab", act: () => { tabTo(button); }, shown: true },
    { name: "same_point", act: () => { pointer({ type: "pointerover", target: button, init: { x: 10, y: 10 } }); }, shown: false },
    { name: "moved", act: () => { pointer({ type: "pointerover", target: button, init: { x: 10, y: 10 } }); pointer({ type: "pointermove", target: button, init: { x: 12, y: 10 } }); }, shown: true },
  ])("watch_tooltips_when_after_escape ($name)", ({ act, shown }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    pointer({ type: "pointermove", target: document.body, init: { x: 10, y: 10 } });
    press({ target: document.body, init: { key: "Escape" } });
    // 実行
    act();
    vi.advanceTimersByTime(500);
    // 検証
    expect(isShown()).toBe(shown);
  });

  // Esc を押した時点でポインターが乗っていたボタンでは、離れるまでホバーで出さない（正常系）
  test.each([
    { name: "moved_on_button", act: () => { pointer({ type: "pointermove", target: button, init: { x: 12, y: 10 } }); }, shown: false },
    { name: "moved_to_icon", act: () => { pointer({ type: "pointerover", target: button.firstElementChild ?? button, init: { x: 12, y: 10 } }); pointer({ type: "pointermove", target: button, init: { x: 12, y: 10 } }); }, shown: false },
    { name: "left_and_back", act: () => { pointer({ type: "pointerover", target: document.body, init: { x: 90, y: 90 } }); pointer({ type: "pointerover", target: button, init: { x: 12, y: 10 } }); }, shown: true },
    { name: "focus", act: () => { tabTo(button); }, shown: true },
  ])("watch_tooltips_when_escape_on_hovered ($name)", ({ act, shown }) => {
    // 準備
    stop = watchTooltips({ layer, text });
    hoverShown();
    press({ target: document.body, init: { key: "Escape" } });
    expect(isShown()).toBe(false);
    // 実行
    act();
    vi.advanceTimersByTime(500);
    // 検証
    expect(isShown()).toBe(shown);
  });

  // 出る前に Esc を押したら出さない（正常系）
  test("watch_tooltips_when_escape_on_hovered (waiting)", () => {
    // 準備
    stop = watchTooltips({ layer, text });
    pointer({ type: "pointerover", target: button });
    vi.advanceTimersByTime(499);
    // 実行
    press({ target: document.body, init: { key: "Escape" } });
    vi.advanceTimersByTime(1);
    // 検証
    expect(show).not.toHaveBeenCalled();
  });

  // 出している間、対象とツールチップの大きさの変化に追従する（正常系）
  test.each([
    { name: "text", act: () => { button.setAttribute("data-tooltip", "変更後"); }, expected: { text: "変更後", moved: true, hidden: 0 } },
    { name: "rect", act: () => { button.getBoundingClientRect = rect({ left: 300, top: 300, width: 40, height: 40 }); }, expected: { text: "名前", moved: true, hidden: 0 } },
    { name: "layer_size", act: () => { layer.getBoundingClientRect = rect({ left: 0, top: 0, width: 60, height: 30 }); }, expected: { text: "名前", moved: true, hidden: 0 } },
    { name: "removed", act: () => { button.remove(); }, expected: { text: "名前", moved: false, hidden: 1 } },
    { name: "covered", act: () => { hit = document.body; }, expected: { text: "名前", moved: false, hidden: 1 } },
    { name: "empty", act: () => { button.setAttribute("data-tooltip", ""); }, expected: { text: "名前", moved: false, hidden: 1 } },
  ])("watch_tooltips_when_anchor_changed ($name)", ({ act, expected }) => {
    // 準備
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(1000);
    vi.spyOn(document.documentElement, "clientHeight", "get").mockReturnValue(800);
    button.getBoundingClientRect = rect({ left: 100, top: 100, width: 40, height: 40 });
    // 文言の長さで幅が変わる
    layer.getBoundingClientRect = () => new DOMRect(0, 0, (text.textContent ?? "").length * 10, 30);
    stop = watchTooltips({ layer, text });
    tabTo(button);
    const before = `${layer.style.left},${layer.style.top}`;
    // 実行
    act();
    vi.advanceTimersToNextFrame();
    // 検証
    expect(text.textContent).toBe(expected.text);
    expect(`${layer.style.left},${layer.style.top}` !== before).toBe(expected.moved);
    expect(hide).toHaveBeenCalledTimes(expected.hidden);
  });

  // 受け取りを終える（正常系）
  test("watch_tooltips_when_stopped", () => {
    // 準備
    const other = addButton({ label: "ほか" });
    stop = watchTooltips({ layer, text });
    hoverShown();
    // 実行
    stop();
    stop = undefined;
    tabTo(other);
    // 検証
    expect(hide).toHaveBeenCalledTimes(1);
    expect(show).toHaveBeenCalledTimes(1);
  });
});
