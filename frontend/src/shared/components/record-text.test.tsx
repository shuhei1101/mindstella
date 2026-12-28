import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { RecordText } from "@/shared/components/record-text";
import { focusReturned } from "@/shared/core/focus-targets";
import type { LookupRecordId, RecordIdTarget } from "@/shared/core/record-ids";

/** 見本の記録にある ID と中身（D-99 は記録に無い） */
const TARGETS: Record<string, RecordIdTarget> = {
  "D-1": { id: "D-1", kind: "item", title: "保存先の決め方", kindLabel: "検討事項", status: "未決定" },
  "TH-1": { id: "TH-1", kind: "thread", title: "保存先の候補", kindLabel: "スレッド", status: "オープン" },
};

const lookup: LookupRecordId = (id) => TARGETS[id] ?? null;

/** フォーカスを受けた要素の `:focus-visible` を決める（jsdom は、キーボードとポインターのどちらで移ったかを持たない） */
const stubFocusVisible = (visible: boolean): void => {
  // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
  const matches = Object.getOwnPropertyDescriptor(Element.prototype, "matches")?.value as (this: Element, selector: string) => boolean;
  vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
    return selector === ":focus-visible" ? visible : matches.call(this, selector);
  });
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("RecordText", () => {
  // 記録にある ID だけをリンクにし、押すと onOpen を呼ぶ（正常系）
  test("record_text_link", async () => {
    // 準備
    const onOpen = vi.fn();
    const { container } = render(<RecordText text="D-1 の比較（TH-1 の続き、D-99 は除く）" mode="link" lookup={lookup} onOpen={onOpen} />);
    // 実行
    await userEvent.click(screen.getByRole("link", { name: "D-1" }));
    // 検証
    expect(screen.getByRole("link", { name: "D-1" })).toHaveAttribute("href", "#id=D-1");
    expect(screen.getByRole("link", { name: "TH-1" })).toHaveAttribute("href", "#id=TH-1");
    expect(screen.queryByRole("link", { name: "D-99" })).toBeNull();
    expect(container).toHaveTextContent("D-1 の比較（TH-1 の続き、D-99 は除く）");
    expect(onOpen).toHaveBeenCalledWith("D-1");
  });

  // マーカーはフォーカスできる要素にせず、説明を描く（正常系）
  test("record_text_marker", () => {
    // 実行
    const { container } = render(<RecordText text="D-1 の比較（D-99 は除く）" mode="marker" lookup={lookup} descriptionId="ids" />);
    // 検証
    const marker = container.querySelector('[data-record-id="D-1"]');
    expect(marker?.tagName).toBe("SPAN");
    expect(container.querySelector("a, button, [tabindex]")).toBeNull();
    const description = container.querySelector("#ids");
    for (const text of ["保存先の決め方", "D-1", "検討事項", "未決定"]) expect(description).toHaveTextContent(text);
  });

  // 記録にある ID が無いときは文字と中身の無い説明の要素（正常系）
  test("record_text_no_ids", () => {
    // 実行
    const { container } = render(<RecordText text="保存先の比較" mode="marker" lookup={lookup} descriptionId="ids" />);
    // 検証
    expect(container).toHaveTextContent("保存先の比較");
    expect(container.querySelector("[data-record-id]")).toBeNull();
    const description = container.querySelector("#ids");
    expect(description).not.toBeNull();
    expect(description?.textContent).toBe("");
    expect(description).not.toBeVisible();
  });
  // カードのボタンの外部のマーカーを押すと、カードのボタンを押したことにする（正常系）
  test("record_text_marker_card_click", async () => {
    // 準備
    const onCard = vi.fn();
    const { container } = render(
      <div data-card="T-1">
        <button type="button" onClick={onCard}>
          題
        </button>
        <span>
          <RecordText text="D-1 の比較" mode="marker" lookup={lookup} />
        </span>
      </div>,
    );
    const marker = container.querySelector<HTMLElement>('[data-record-id="D-1"]');
    if (marker === null) throw new Error("マーカーがありません");
    // 実行
    await userEvent.click(marker);
    // 検証
    expect(onCard).toHaveBeenCalledTimes(1);
  });
  // カードの先頭にお気に入りの星があっても、マーカーはカードのタイトルのボタン（data-id）を押す（正常系）
  test("record_text_marker_card_click_when_favorite", async () => {
    // 準備
    const onCard = vi.fn();
    const onStar = vi.fn();
    const { container } = render(
      <div data-card="T-1">
        <button type="button" aria-pressed={false} onClick={onStar}>
          星
        </button>
        <button type="button" data-id="T-1" onClick={onCard}>
          題
        </button>
        <span>
          <RecordText text="D-1 の比較" mode="marker" lookup={lookup} />
        </span>
      </div>,
    );
    const marker = container.querySelector<HTMLElement>('[data-record-id="D-1"]');
    if (marker === null) throw new Error("マーカーがありません");
    // 実行
    await userEvent.click(marker);
    // 検証
    expect(onCard).toHaveBeenCalledTimes(1);
    expect(onStar).not.toHaveBeenCalled();
  });
  // 指で押したときはツールチップを出さず 1 回で開く（正常系）
  test("record_text_when_touch", () => {
    // 準備
    const onOpen = vi.fn();
    render(<RecordText text="D-1 の比較" mode="link" lookup={lookup} onOpen={onOpen} />);
    const link = screen.getByRole("link", { name: "D-1" });
    // 実行（jsdom は PointerEvent を持たないため、pointerType を持つ Event を送信する）
    const down = new Event("pointerdown", { bubbles: true });
    Object.defineProperty(down, "pointerType", { value: "touch" });
    act(() => {
      link.dispatchEvent(down);
      fireEvent.mouseEnter(link);
      fireEvent.focus(link);
    });
    const tipShown = document.querySelector('[role="tooltip"]') !== null;
    fireEvent.click(link);
    // 検証
    expect(tipShown).toBe(false);
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen).toHaveBeenCalledWith("D-1");
  });

  // tooltip が偽のマーカーはツールチップを出さない（正常系）
  test("record_text_marker_without_tooltip", () => {
    // 準備
    const { container } = render(
      <button type="button">
        <RecordText text="D-1 の決め方" mode="marker" lookup={lookup} descriptionId="ids" tooltip={false} />
      </button>,
    );
    const marker = container.querySelector<HTMLElement>('[data-record-id="D-1"]');
    // 実行
    act(() => {
      if (marker !== null) fireEvent.mouseEnter(marker);
      fireEvent.focus(screen.getByRole("button"));
    });
    // 検証
    expect(document.querySelector('[role="tooltip"]')).toBeNull();
    expect(marker?.tagName).toBe("SPAN");
    expect(container.querySelector("#ids")).toHaveTextContent("保存先の決め方");
  });

  // 閉じた処理が移したフォーカスではツールチップを出さない（正常系）
  test.each(["link", "marker"] as const)("record_text_when_focus_returned (%s)", (mode) => {
    // 準備
    const screenOf = (find: typeof lookup) => (
      <>
        {mode === "link" ? <RecordText text="D-1 の比較" mode={mode} lookup={find} /> : <button type="button"><RecordText text="D-1 の比較" mode={mode} lookup={find} /></button>}
        <button type="button">別のボタン</button>
      </>
    );
    const { rerender } = render(screenOf(lookup));
    const target = mode === "link" ? screen.getByRole("link", { name: "D-1" }) : screen.getByRole("button", { name: "D-1 の比較" });
    const tipShown = (): boolean => document.querySelector('[role="tooltip"]') !== null;
    // 前のテストの指の操作の記録を、マウスに戻す
    fireEvent(document.body, Object.assign(new Event("pointerdown", { bubbles: true }), { pointerType: "mouse" }));
    // 実行
    act(() => { focusReturned(target); });
    const afterReturned = tipShown();
    rerender(screenOf((id) => lookup(id)));
    const afterRedrawn = tipShown();
    act(() => { screen.getByRole("button", { name: "別のボタン" }).focus(); });
    act(() => { target.focus(); });
    // 検証
    expect(afterReturned).toBe(false);
    expect(afterRedrawn).toBe(false);
    expect(tipShown()).toBe(true);
  });

  /** `link` か、行のボタンの中の `marker` を、keydown を受ける要素の中に描く */
  const escapeScreen = ({ mode, find = lookup, onKeyDown }: { mode: "link" | "marker"; find?: LookupRecordId; onKeyDown?: () => void }) => (
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions -- ツールチップが止めた Esc が届かないことを確認する
    <div onKeyDown={onKeyDown}>
      {mode === "link" ? <RecordText text="D-1 の比較" mode={mode} lookup={find} /> : <button type="button"><RecordText text="D-1 の比較" mode={mode} lookup={find} /></button>}
      <button type="button">別のボタン</button>
    </div>
  );
  const tipOf = (): Element | null => document.querySelector('[role="tooltip"]');
  const markerOf = (): HTMLElement => document.querySelector<HTMLElement>('[data-record-id="D-1"]') as HTMLElement;
  const hostOf = (mode: "link" | "marker"): HTMLElement => (mode === "link" ? screen.getByRole("link", { name: "D-1" }) : screen.getByRole("button", { name: "D-1 の比較" }));
  /** 前のテストの指の操作の記録を、マウスに戻す */
  const useMouse = (): void => { fireEvent(document.body, Object.assign(new Event("pointerdown", { bubbles: true }), { pointerType: "mouse" })); };
  /** Esc を押し、既定の動作が止められたかを返却する */
  const pressEscape = (): boolean => !fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });

  // Esc でツールチップのみを閉じ、フォーカスを残す（正常系）
  test.each([
    { mode: "link" as const, by: "focus" },
    { mode: "link" as const, by: "hover" },
    { mode: "marker" as const, by: "focus" },
    { mode: "marker" as const, by: "hover" },
  ])("record_text_when_escape ($mode $by)", ({ mode, by }) => {
    // 準備
    const onParent = vi.fn();
    const onDocument = vi.fn();
    document.addEventListener("keydown", onDocument);
    render(escapeScreen({ mode, onKeyDown: onParent }));
    useMouse();
    act(() => {
      if (by === "focus") hostOf(mode).focus();
      else fireEvent.mouseEnter(markerOf());
    });
    const shown = tipOf() !== null;
    const focused = document.activeElement;
    // 実行
    const prevented = pressEscape();
    // 検証
    expect(shown).toBe(true);
    expect(tipOf()).toBeNull();
    expect(prevented).toBe(true);
    expect(onParent).not.toHaveBeenCalled();
    expect(onDocument).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(focused);
    // 実行
    const preventedAgain = pressEscape();
    document.removeEventListener("keydown", onDocument);
    // 検証
    expect(preventedAgain).toBe(false);
    expect(onDocument).toHaveBeenCalledTimes(1);
  });

  // Esc で閉じた後は、描き直しても再び出さない（正常系）
  test.each(["hover", "focus"])("record_text_when_redrawn_after_escape (%s)", (by) => {
    // 準備
    const { rerender } = render(escapeScreen({ mode: "marker" }));
    useMouse();
    act(() => { hostOf("marker").focus(); });
    pressEscape();
    // 実行
    rerender(escapeScreen({ mode: "marker", find: (id) => lookup(id) }));
    // 検証
    expect(tipOf()).toBeNull();
    // 実行
    act(() => {
      if (by === "hover") {
        fireEvent.mouseEnter(markerOf());
        return;
      }
      screen.getByRole("button", { name: "別のボタン" }).focus();
      hostOf("marker").focus();
    });
    // 検証
    expect(tipOf()).toHaveTextContent("保存先の決め方");
  });

  // ボタンのツールチップを出している間は、Esc で閉じない（正常系）
  test("record_text_when_escape_with_button_tooltip", () => {
    // 準備
    const layer = document.createElement("div");
    layer.setAttribute("data-tooltip-layer", "");
    layer.setAttribute("data-escape", "own");
    document.body.append(layer);
    render(escapeScreen({ mode: "marker" }));
    useMouse();
    act(() => { hostOf("marker").focus(); });
    // 実行
    const prevented = pressEscape();
    const kept = tipOf() !== null;
    layer.removeAttribute("data-escape");
    pressEscape();
    layer.remove();
    // 検証
    expect(prevented).toBe(false);
    expect(kept).toBe(true);
    expect(tipOf()).toBeNull();
  });

  /** 行のボタンの中に、D-1 と TH-1 を持つ `marker` を描く */
  const twoIds = <button type="button"><RecordText text="D-1 の比較（TH-1 の続き）" mode="marker" lookup={lookup} /></button>;
  const threadMarker = (): HTMLElement => document.querySelector<HTMLElement>('[data-record-id="TH-1"]') as HTMLElement;

  // キーボードのフォーカスがある間は、ポインターの動きでツールチップを変えない（正常系）
  test.each([
    { name: "link", mode: "link" as const, hoverFirst: false },
    { name: "link_hovered_first", mode: "link" as const, hoverFirst: true },
    { name: "marker_other_id", mode: "marker" as const, hoverFirst: false },
  ])("record_text_when_keyboard_focus_pointer_left ($name)", ({ mode, hoverFirst }) => {
    // 準備
    stubFocusVisible(true);
    render(mode === "link" ? escapeScreen({ mode }) : twoIds);
    useMouse();
    const host = mode === "link" ? hostOf(mode) : screen.getByRole("button");
    const hovered = mode === "link" ? markerOf() : threadMarker();
    // 実行
    if (hoverFirst) fireEvent.mouseEnter(hovered);
    act(() => { host.focus(); });
    if (!hoverFirst) fireEvent.mouseEnter(hovered);
    const whileHovered = tipOf()?.textContent;
    fireEvent.mouseLeave(hovered);
    // 検証
    expect(whileHovered).toContain("保存先の決め方");
    expect(tipOf()).toHaveTextContent("保存先の決め方");
    expect(document.activeElement).toBe(host);
  });

  // ポインターの押下で移ったフォーカスでは、離れた場合に閉じる（正常系）
  test("record_text_when_pointer_focus_left", () => {
    // 準備
    stubFocusVisible(false);
    render(twoIds);
    useMouse();
    act(() => { screen.getByRole("button").focus(); });
    // 実行
    fireEvent.mouseEnter(threadMarker());
    const whileHovered = tipOf()?.textContent;
    fireEvent.mouseLeave(threadMarker());
    // 検証
    expect(whileHovered).toContain("保存先の候補");
    expect(tipOf()).toBeNull();
  });

  // Esc で閉じた後にポインターで表示すると、離れた場合に閉じる（正常系）
  test.each(["link", "marker"] as const)("record_text_when_hovered_after_escape (%s)", (mode) => {
    // 準備
    stubFocusVisible(true);
    render(escapeScreen({ mode }));
    useMouse();
    act(() => { hostOf(mode).focus(); });
    pressEscape();
    // 実行
    fireEvent.mouseEnter(markerOf());
    const whileHovered = tipOf()?.textContent;
    fireEvent.mouseLeave(markerOf());
    // 検証
    expect(whileHovered).toContain("保存先の決め方");
    expect(tipOf()).toBeNull();
    expect(document.activeElement).toBe(hostOf(mode));
  });
});
