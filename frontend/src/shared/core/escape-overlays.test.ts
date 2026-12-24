import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { type EscapeState, escapeStateOf, frontModal, hasOpenOverlay, watchEscapeState } from "@/shared/core/escape-overlays";

/** 画面の要素を配置し、`data-press` を持つ要素（無ければ body）を返却する */
const place = (html: string): Element => {
  document.body.innerHTML = html;
  return document.querySelector("[data-press]") ?? document.body;
};

const escapeKey = (): KeyboardEvent => new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });

beforeEach(() => {
  // jsdom は popover を開かないため、開いた状態を属性で持つ
  // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
  const matches = Object.getOwnPropertyDescriptor(Element.prototype, "matches")?.value as (this: Element, selector: string) => boolean;
  vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
    return selector === ":popover-open" ? this.hasAttribute("data-test-open") : matches.call(this, selector);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

describe("hasOpenOverlay", () => {
  // 開いている部品を検出する（正常系）
  test.each([
    { name: "button_tooltip", open: '<div data-tooltip-layer data-escape="own"></div>', closed: "<div data-tooltip-layer></div>" },
    { name: "term_tip", open: '<div id="term-tip" data-test-open></div>', closed: '<div id="term-tip"></div>' },
    { name: "comment_popover", open: '<div class="mdmark-comment-popover"></div>', closed: "" },
    { name: "footnote", open: '<span class="mdmark-fn-ref is-open"></span>', closed: '<span class="mdmark-fn-ref"></span>' },
    { name: "term", open: '<span class="mdmark-term-wrap is-open"></span>', closed: '<span class="mdmark-term-wrap"></span>' },
    { name: "diagram_tip", open: '<div class="mdmark-diagram-tip"></div>', closed: '<div class="mdmark-diagram-tip" hidden></div>' },
    { name: "table_filter", open: '<div class="mdmark-filter-drawer"></div>', closed: '<div class="mdmark-filter-drawer" hidden></div>' },
    { name: "table_menu", open: '<div class="mdmark-table-menu-panel"></div>', closed: '<div class="mdmark-table-menu-panel" hidden></div>' },
  ])("has_open_overlay ($name)", ({ open, closed }) => {
    // 実行
    const opened = hasOpenOverlay(place(open));
    const shut = hasOpenOverlay(place(closed));
    // 検証
    expect(opened).toBe(true);
    expect(shut).toBe(false);
  });

  // 部品の中で押した場合にのみ閉じる部品は、中で押したときだけ検出する（正常系）
  test.each([
    { name: "mantine_popover", open: "<div data-mantine-escape-popover>{}</div>", closed: "<div>{}</div>" },
    { name: "copy_panel", open: '<div class="mdmark-copy-panel">{}</div>', closed: "<div>{}</div>" },
    { name: "diagram_export", open: '<figure class="mdmark-diagram"><div class="mdmark-diagram-export"></div>{}</figure>', closed: '<figure class="mdmark-diagram"><div class="mdmark-diagram-export" hidden></div>{}</figure>' },
    { name: "side_toc", open: '<aside class="mdmark-side-toc" data-open>{}</aside>', closed: '<aside class="mdmark-side-toc">{}</aside>' },
    { name: "diagram_band", open: '<div class="map-band"><div class="map-band-steps">{}</div></div>', closed: '<div class="map-band is-idle"><div class="map-band-steps">{}</div></div>' },
  ])("has_open_overlay_inside ($name)", ({ open, closed }) => {
    // 準備
    const press = "<button data-press></button>";
    // 実行
    const inside = hasOpenOverlay(place(open.replace("{}", press)));
    const outside = hasOpenOverlay(place(open.replace("{}", "") + press));
    const shut = hasOpenOverlay(place(closed.replace("{}", press)));
    // 検証
    expect(inside).toBe(true);
    expect(outside).toBe(false);
    expect(shut).toBe(false);
  });

  // 図の選択は、その図の中で押した場合のみ検出する（正常系）
  test.each([
    { name: "selected", html: '<figure class="mdmark-diagram"><i data-selected></i><button data-press></button></figure>', expected: true },
    { name: "selected_class", html: '<figure class="mdmark-diagram"><i class="is-selected"></i><button data-press></button></figure>', expected: true },
    { name: "outside", html: '<figure class="mdmark-diagram"><i data-selected></i></figure><button data-press></button>', expected: false },
    { name: "not_selected", html: '<figure class="mdmark-diagram"><button data-tool="back" disabled></button><button data-press></button></figure>', expected: false },
    { name: "entered", html: '<figure class="mdmark-diagram"><button data-tool="back"></button><button data-press></button></figure>', expected: true },
    { name: "sequence_entered", html: '<figure class="mdmark-diagram"><i class="map-participant"></i><button data-tool="back"></button><button data-press></button></figure>', expected: false },
  ])("has_open_overlay_when_diagram ($name)", ({ html, expected }) => {
    // 実行・検証
    expect(hasOpenOverlay(place(html))).toBe(expected);
  });
});

describe("frontModal", () => {
  // 一番手前のモーダルを返却する（正常系）
  test.each([
    { name: "document_order", html: '<div aria-modal="true" id="first"></div><div aria-modal="true" id="second"></div>', expected: "second" },
    { name: "z_index", html: '<div style="--mb-z-index: 201"><div aria-modal="true" id="first"></div></div><div style="--mb-z-index: 200"><div aria-modal="true" id="second"></div></div>', expected: "first" },
    { name: "native_dialog", html: '<dialog open id="native"></dialog><div aria-modal="true" id="first"></div>', expected: "native" },
    { name: "side_panel", html: '<div aria-modal="true" data-side-panel id="first"></div>', expected: undefined },
    { name: "none", html: "", expected: undefined },
  ])("front_modal ($name)", ({ html, expected }) => {
    // 準備
    place(html);
    // 実行・検証
    expect(frontModal()?.id).toBe(expected);
  });
});

describe("escapeStateOf", () => {
  // 同じイベントでは最初の状態を返却する（正常系）
  test("escape_state_of", () => {
    // 準備
    place('<div aria-modal="true" id="first"></div>');
    const modal = document.querySelector("#first");
    const event = escapeKey();
    // 実行
    const before = escapeStateOf(event);
    modal?.remove();
    const after = escapeStateOf(event);
    const another = escapeStateOf(escapeKey());
    // 検証
    expect(before.modal).toBe(modal);
    expect(after.modal).toBe(modal);
    expect(another.modal).toBeNull();
  });
});

describe("watchEscapeState", () => {
  // 後から登録した処理がモーダルを削除しても、押した時点の状態が残る（正常系）
  test("watch_escape_state", () => {
    // 準備
    place('<div aria-modal="true" id="first"></div>');
    const modal = document.querySelector("#first");
    const states: EscapeState[] = [];
    const remove = (): void => { modal?.remove(); };
    const read = (event: KeyboardEvent): void => { states.push(escapeStateOf(event)); };
    const stop = watchEscapeState();
    window.addEventListener("keydown", remove, true);
    window.addEventListener("keydown", read, true);
    // 実行
    document.body.dispatchEvent(escapeKey());
    // 検証
    expect(states.map((state) => state.modal)).toEqual([modal]);
    // 後始末
    stop();
    window.removeEventListener("keydown", remove, true);
    window.removeEventListener("keydown", read, true);
  });
});
