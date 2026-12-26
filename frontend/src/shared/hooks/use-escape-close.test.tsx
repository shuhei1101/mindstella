import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { type EscapeLayer, useEscapeClose, useEscapeLayer } from "@/shared/hooks/use-escape-close";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";

const Layer = ({ layer, onEscape }: { layer: EscapeLayer; onEscape: () => void }) => {
  useEscapeLayer({ layer, onEscape });
  return null;
};

const LAYERS: readonly EscapeLayer[] = ["drawer", "left", "right"];

type HostProps = { layers?: readonly EscapeLayer[]; onEscape: (layer: EscapeLayer) => void; raised?: boolean; overlapsLeft?: boolean; ruleShown?: boolean; children?: ReactNode };

/** 外枠の代わりに Esc を受け、指定したレイヤーを登録する */
const Host = ({ layers = LAYERS, onEscape, raised = false, overlapsLeft = false, ruleShown = false, children }: HostProps) => {
  useEscapeClose({ raised, overlapsLeft, ruleShown });
  return (
    <>
      {layers.map((layer) => <Layer key={layer} layer={layer} onEscape={() => { onEscape(layer); }} />)}
      {children}
    </>
  );
};

/** 要素の中の文字を選択する */
const selectText = (element: Element): void => {
  const range = document.createRange();
  range.selectNodeContents(element);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
};

const initialWidth = window.innerWidth;

afterEach(() => {
  window.innerWidth = initialWidth;
  window.getSelection()?.removeAllRanges();
  usePanelFrontStore.setState({ front: "left" });
});

describe("useEscapeLayer", () => {
  // 最新の処理を呼び、外れたら呼ばない（正常系）
  test("use_escape_layer", async () => {
    // 準備
    const before = vi.fn();
    const after = vi.fn();
    const { rerender } = render(<Host layers={["right"]} onEscape={before} />);
    rerender(<Host layers={["right"]} onEscape={after} />);
    // 実行
    await userEvent.keyboard("{Escape}");
    rerender(<Host layers={[]} onEscape={after} />);
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(before).not.toHaveBeenCalled();
    expect(after).toHaveBeenCalledTimes(1);
  });
});

describe("useEscapeClose", () => {
  // 変換中の Esc では何も閉じない（正常系）
  test.each([
    { name: "is_composing", init: { isComposing: true } },
    { name: "key_code", init: { keyCode: 229 } },
  ])("use_escape_close_when_composing ($name)", ({ init }) => {
    // 準備
    const onEscape = vi.fn();
    const onKeyDown = vi.fn();
    render(<Host onEscape={onEscape}><input onKeyDown={onKeyDown} /></Host>);
    const input = screen.getByRole("textbox");
    input.focus();
    // 実行
    fireEvent.keyDown(input, { key: "Escape", ...init });
    // 検証
    expect(onEscape).not.toHaveBeenCalled();
    expect(onKeyDown).not.toHaveBeenCalled();
    expect(input).toHaveFocus();
  });

  // 書き換えの入力欄は部品に任せる（正常系）
  test("use_escape_close_when_editing", async () => {
    // 準備
    const onEscape = vi.fn();
    const onKeyDown = vi.fn((event: { stopPropagation: () => void }) => { event.stopPropagation(); });
    render(<Host onEscape={onEscape}><input data-mantine-stop-propagation="true" onKeyDown={onKeyDown} /><div data-selection-entry /></Host>);
    screen.getByRole("textbox").focus();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onKeyDown).toHaveBeenCalledTimes(1);
    expect(onEscape).not.toHaveBeenCalled();
  });

  // 手前にポップオーバーかモーダルがある間はレイヤーを閉じない（正常系）
  test.each([
    { name: "mantine_popover", html: "<div data-mantine-escape-popover><input /></div>", focused: true },
    { name: "button_tooltip", html: '<div data-tooltip-layer data-escape="own"></div>', focused: false },
    { name: "table_filter", html: '<div class="mdmark-filter-drawer"><input /></div>', focused: true },
    { name: "diagram_selected", html: '<figure class="mdmark-diagram"><i data-selected></i><input /></figure>', focused: true },
    { name: "aria_modal", html: '<div aria-modal="true"></div>', focused: false },
    { name: "native_dialog", html: "<dialog open></dialog>", focused: false },
  ])("use_escape_close_when_layered ($name)", async ({ html, focused }) => {
    // 準備
    const onEscape = vi.fn();
    const { container } = render(<Host onEscape={onEscape}><div data-testid="overlay" /></Host>);
    screen.getByTestId("overlay").innerHTML = html;
    const input = container.querySelector("input");
    input?.focus();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onEscape).not.toHaveBeenCalled();
    if (focused) expect(input).toHaveFocus();
  });

  // 後から document に登録した部品の処理で閉じる図のツールチップがある間は、レイヤーを閉じない（正常系）
  test("use_escape_close_when_layered (diagram_tip)", async () => {
    // 準備
    const onEscape = vi.fn();
    render(<Host onEscape={onEscape}><div className="mdmark-diagram-tip" /></Host>);
    const prevent = (event: Event): void => { event.preventDefault(); };
    document.addEventListener("keydown", prevent);
    // 実行
    await userEvent.keyboard("{Escape}");
    document.removeEventListener("keydown", prevent);
    // 検証
    expect(onEscape).not.toHaveBeenCalled();
  });

  // モーダルが先に閉じても、押した時点で開いていればレイヤーを閉じない（正常系）
  test("use_escape_close_when_layered (closed_first)", async () => {
    // 準備
    const onEscape = vi.fn();
    render(<Host onEscape={onEscape}><div data-testid="overlay" /></Host>);
    const overlay = screen.getByTestId("overlay");
    overlay.innerHTML = '<div aria-modal="true"></div>';
    const close = (): void => { overlay.replaceChildren(); };
    window.addEventListener("keydown", close, true);
    // 実行
    await userEvent.keyboard("{Escape}");
    window.removeEventListener("keydown", close, true);
    // 検証
    expect(overlay).toBeEmptyDOMElement();
    expect(onEscape).not.toHaveBeenCalled();
  });

  // 選んだ箇所の入口のみを閉じる（正常系）
  test.each([
    { name: "entry", inside: null, outside: <div data-selection-entry />, focus: false },
    { name: "mdmark_comment", inside: <button type="button" className="mdmark-comment-add">入口</button>, outside: null, focus: false },
    { name: "mdmark_actions", inside: <div className="mdmark-selection-actions" />, outside: null, focus: false },
    { name: "entry_focused", inside: null, outside: <div data-selection-entry><button type="button">入口</button></div>, focus: true },
    { name: "mdmark_focused", inside: <button type="button" className="mdmark-comment-add">入口</button>, outside: null, focus: true },
  ])("use_escape_close_when_selection_entry ($name)", ({ inside, outside, focus }) => {
    // 準備
    const onEscape = vi.fn();
    const later = vi.fn();
    render(
      <Host onEscape={onEscape}>
        <div data-selection-scope tabIndex={-1} data-testid="scope"><p>選ぶ文</p>{inside}</div>
        {outside}
        <div aria-modal="true" />
      </Host>,
    );
    window.addEventListener("keydown", later, true);
    if (focus) screen.getByRole("button", { name: "入口" }).focus();
    selectText(screen.getByText("選ぶ文"));
    // 実行
    const notPrevented = fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    window.removeEventListener("keydown", later, true);
    // 検証
    expect(window.getSelection()?.isCollapsed).toBe(true);
    expect(notPrevented).toBe(false);
    expect(later).not.toHaveBeenCalled();
    expect(onEscape).not.toHaveBeenCalled();
    expect(focus ? screen.getByTestId("scope") : document.body).toHaveFocus();
  });

  // 隠れた mdmark のボタンは入口とみなさない（正常系）
  test.each([
    { name: "not_selected", hidden: false, selected: false },
    { name: "hidden", hidden: true, selected: true },
  ])("use_escape_close_when_selection_hidden ($name)", async ({ hidden, selected }) => {
    // 準備
    const onEscape = vi.fn();
    render(
      <Host layers={["right"]} onEscape={onEscape}>
        <p>選ぶ文</p>
        <button type="button" className="mdmark-comment-add" hidden={hidden} />
        {hidden && <div className="mdmark-selection-actions" hidden />}
      </Host>,
    );
    if (selected) selectText(screen.getByText("選ぶ文"));
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onEscape).toHaveBeenCalledExactlyOnceWith("right");
  });

  // 先に部品が処理した Esc では閉じない（正常系）
  test("use_escape_close_when_prevented", async () => {
    // 準備
    const onEscape = vi.fn();
    render(<Host layers={["right"]} onEscape={onEscape}><button type="button" onKeyDown={(event) => { event.preventDefault(); }}>部品</button></Host>);
    screen.getByRole("button", { name: "部品" }).focus();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onEscape).not.toHaveBeenCalled();
  });

  // ドロワーを最初に閉じる（正常系）
  test.each([{ name: "body", focus: false }, { name: "input", focus: true }])("use_escape_close_when_drawer ($name)", async ({ focus }) => {
    // 準備
    const onEscape = vi.fn();
    render(<Host onEscape={onEscape}><input /></Host>);
    if (focus) screen.getByRole("textbox").focus();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onEscape).toHaveBeenCalledExactlyOnceWith("drawer");
  });

  // 入力欄からフォーカスを外すのみにする（正常系）
  test.each([
    { name: "left_panel", place: "left" },
    { name: "right_panel", place: "right" },
    { name: "outside", place: "outside" },
  ])("use_escape_close_when_text_entry ($name)", async ({ place }) => {
    // 準備
    window.innerWidth = 1440;
    const onEscape = vi.fn();
    render(<Host layers={["left", "right"]} onEscape={onEscape} overlapsLeft><aside data-side-panel><input aria-label="left" /></aside><aside><input aria-label="right" /></aside><input aria-label="outside" /></Host>);
    const input = screen.getByRole("textbox", { name: place });
    input.focus();
    usePanelFrontStore.setState({ front: "detail" });
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(input).not.toHaveFocus();
    expect(onEscape).not.toHaveBeenCalled();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onEscape).toHaveBeenCalledExactlyOnceWith("right");
  });

  // 左右を両方開いている場合は手前の側を閉じる（正常系）
  test.each([
    { name: "behind_scrim", width: 1440, raised: false, overlapsLeft: false, front: "detail" as const, expected: "left" },
    { name: "wide_left", width: 1440, raised: false, overlapsLeft: true, front: "left" as const, expected: "left" },
    { name: "wide_detail", width: 1440, raised: false, overlapsLeft: true, front: "detail" as const, expected: "right" },
    { name: "narrow_pinned", width: 900, raised: false, overlapsLeft: true, front: "detail" as const, expected: "left" },
    { name: "narrow_raised", width: 900, raised: true, overlapsLeft: true, front: "left" as const, expected: "right" },
  ])("use_escape_close_when_both ($name)", async ({ width, raised, overlapsLeft, front, expected }) => {
    // 準備
    window.innerWidth = width;
    usePanelFrontStore.setState({ front });
    const onEscape = vi.fn();
    render(<Host layers={["left", "right"]} onEscape={onEscape} raised={raised} overlapsLeft={overlapsLeft} />);
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onEscape).toHaveBeenCalledExactlyOnceWith(expected);
  });

  // 片方のみの場合はフォーカスの位置によらず閉じる（正常系）
  test.each([
    { layer: "left" as const, focus: false },
    { layer: "left" as const, focus: true },
    { layer: "right" as const, focus: false },
    { layer: "right" as const, focus: true },
  ])("use_escape_close_when_single ($layer $focus)", async ({ layer, focus }) => {
    // 準備
    const onEscape = vi.fn();
    render(<Host layers={[layer]} onEscape={onEscape}><button type="button">中</button></Host>);
    if (focus) screen.getByRole("button", { name: "中" }).focus();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onEscape).toHaveBeenCalledExactlyOnceWith(layer);
  });

  // 左のパネルから開いたワークスペースルールのペインが前にある間は、何も閉じない（正常系）
  test.each([
    { name: "wide_front", width: 1440, raised: true, front: "detail" as const, closed: false },
    { name: "wide_back", width: 1440, raised: true, front: "left" as const, closed: true },
    { name: "narrow", width: 900, raised: true, front: "left" as const, closed: false },
    { name: "pinned", width: 1440, raised: false, front: "detail" as const, closed: true },
  ])("use_escape_close_when_rule_raised ($name)", ({ width, raised, front, closed }) => {
    // 準備
    window.innerWidth = width;
    usePanelFrontStore.setState({ front });
    const onEscape = vi.fn();
    render(<Host layers={["left"]} onEscape={onEscape} raised={raised} overlapsLeft ruleShown />);
    // 実行
    const prevented = !fireEvent.keyDown(document.body, { key: "Escape" });
    // 検証
    expect(onEscape.mock.calls).toEqual(closed ? [["left"]] : []);
    expect(prevented).toBe(closed);
  });
});
