import { MantineProvider } from "@mantine/core";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { ConfirmDialogProvider, useConfirmDialog } from "@/shared/components/confirm-dialog";
import { ModalFrame } from "@/shared/components/modal-frame";
import { watchEscapeState } from "@/shared/core/escape-overlays";
import { theme } from "@/shared/styles/theme";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

/** 「開く」でモーダルを開閉する画面。`redraw` は開いている間に「開く」を描かない */
const Host = ({ mounted = true, redraw = false, removed = false, target, onClosed }: { mounted?: boolean; redraw?: boolean; removed?: boolean; target?: "opener" | "second"; onClosed?: () => void }) => {
  const [opened, setOpened] = useState(false);
  const [gone, setGone] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const second = useRef<HTMLButtonElement>(null);
  const returnFocusTo = target === undefined ? {} : { returnFocusTo: () => (target === "opener" ? [opener.current] : [null, second.current]) };
  const close = (): void => {
    onClosed?.();
    setOpened(false);
  };
  const open = (): void => {
    setOpened(true);
    if (removed) setGone(true);
  };
  return (
    <>
      <main>{gone || (redraw && opened) ? null : <button ref={opener} type="button" onClick={open}>開く</button>}</main>
      <button ref={second} type="button">2 つ目</button>
      <input aria-label="入力欄" />
      {mounted && !opened ? null : <ModalFrame title="変更履歴" opened={opened} onClose={close} {...returnFocusTo}><button type="button">中身</button></ModalFrame>}
    </>
  );
};

describe("ModalFrame", () => {
  // 見出しをモーダルの名前にし、閉じるボタンと見出しのフォーカスを引数で分ける（正常系）
  test.each([
    { name: "title", props: {}, closes: 0, focused: false },
    { name: "close_label", props: { closeLabel: "変更履歴を閉じる" }, closes: 1, focused: false },
    { name: "title_hidden", props: { titleHidden: true, focusTitle: true }, closes: 0, focused: true },
  ])("modal_frame[$name]", async ({ props, closes, focused }) => {
    // 実行
    render(<ModalFrame title="変更履歴" onClose={vi.fn()} {...props}><p>中身</p></ModalFrame>);
    // 検証
    const dialog = await screen.findByRole("dialog", { name: "変更履歴" });
    expect(within(dialog).queryAllByRole("button", { name: "変更履歴を閉じる" })).toHaveLength(closes);
    if (focused) await vi.waitFor(() => { expect(within(dialog).getByText("変更履歴")).toHaveFocus(); }, WAIT_TIMEOUT_MS);
    else expect(within(dialog).getByText("変更履歴")).not.toHaveFocus();
  });

  // 閉じる操作を通知する（正常系）
  test.each([
    { operation: "button" },
    { operation: "escape" },
    { operation: "outside" },
  ])("modal_frame_when_close[$operation]", async ({ operation }) => {
    // 準備
    const onClose = vi.fn();
    render(<ModalFrame title="変更履歴" closeLabel="閉じる" onClose={onClose}><p>中身</p></ModalFrame>);
    const dialog = await screen.findByRole("dialog", { name: "変更履歴" });
    // 実行
    if (operation === "button") await userEvent.click(within(dialog).getByRole("button", { name: "閉じる" }));
    if (operation === "escape") await userEvent.keyboard("{Escape}");
    if (operation === "outside") await userEvent.click(document.querySelector(".mantine-Modal-overlay") ?? document.body);
    // 検証
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // 説明のみを読み上げの説明にする（正常系）
  test.each([
    { name: "description", props: { description: "話した内容は破棄します。" } },
    { name: "none", props: {} },
  ])("modal_frame_when_description[$name]", async ({ props }) => {
    // 実行
    render(<ModalFrame title="録音を取り消しますか" onClose={vi.fn()} {...props}><button type="button">取り消す</button></ModalFrame>);
    // 検証
    const dialog = await screen.findByRole("dialog", { name: "録音を取り消しますか" });
    if (props.description === undefined) expect(dialog).not.toHaveAttribute("aria-describedby");
    else expect(dialog).toHaveAccessibleDescription(props.description);
  });

  // 閉じた後に、開く前の要素か指定した候補へフォーカスを移す（正常系）
  test.each([
    { name: "mounted", props: {}, expected: "開く" },
    { name: "toggled", props: { mounted: false }, expected: "開く" },
    { name: "redrawn", props: { redraw: true, target: "opener" as const }, expected: "開く" },
    { name: "second_candidate", props: { target: "second" as const }, expected: "2 つ目" },
  ])("modal_frame_when_focus_return[$name]", async ({ props, expected }) => {
    // 準備
    render(<Host {...props} />);
    await userEvent.click(screen.getByRole("button", { name: "開く" }));
    const dialog = await screen.findByRole("dialog", { name: "変更履歴" });
    await vi.waitFor(() => { expect(dialog).toContainElement(document.activeElement as HTMLElement); }, WAIT_TIMEOUT_MS);
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await vi.waitFor(() => { expect(screen.getByRole("button", { name: expected })).toHaveFocus(); }, WAIT_TIMEOUT_MS);
  });

  // 元の要素が無ければ main へフォーカスを移す（正常系）
  test("modal_frame_when_focus_return[missing]", async () => {
    // 準備
    render(<Host removed />);
    await userEvent.click(screen.getByRole("button", { name: "開く" }));
    const dialog = await screen.findByRole("dialog", { name: "変更履歴" });
    await vi.waitFor(() => { expect(dialog).toContainElement(document.activeElement as HTMLElement); }, WAIT_TIMEOUT_MS);
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await vi.waitFor(() => { expect(screen.getByRole("main")).toHaveFocus(); }, WAIT_TIMEOUT_MS);
    expect(screen.getByRole("main")).toHaveAttribute("tabindex", "-1");
  });

  // 使用する側が移したフォーカスを変えない（正常系）
  test("modal_frame_when_focus_kept[moved]", async () => {
    // 準備
    render(<Host onClosed={() => { document.querySelector("input")?.focus(); }} />);
    await userEvent.click(screen.getByRole("button", { name: "開く" }));
    await screen.findByRole("dialog", { name: "変更履歴" });
    // 実行
    await userEvent.keyboard("{Escape}");
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    // 検証
    expect(screen.getByRole("textbox", { name: "入力欄" })).toHaveFocus();
  });

  // フォーカスが無かった状態を変えない（正常系）
  test("modal_frame_when_focus_kept[none]", async () => {
    // 準備
    const { rerender } = render(<><main /><ModalFrame title="変更履歴" onClose={vi.fn()}><button type="button">中身</button></ModalFrame></>);
    await screen.findByRole("dialog", { name: "変更履歴" });
    // 実行
    rerender(<main />);
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    // 検証
    expect(document.body).toHaveFocus();
  });
});

/** 押すと確認ダイアログを開き、結果を通知するボタン */
const Asker = ({ onResult }: { onResult: (confirmed: boolean) => void }) => {
  const confirm = useConfirmDialog();
  return <button type="button" onClick={() => { void confirm({ title: "入力を破棄しますか" }).then(onResult); }}>確認する</button>;
};

describe("ModalFrame Esc", () => {
  let stopWatching: (() => void) | undefined;

  beforeEach(() => {
    // jsdom は popover を開かないため、開いた状態を属性で持つ
    // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
    const matches = Object.getOwnPropertyDescriptor(Element.prototype, "matches")?.value as (this: Element, selector: string) => boolean;
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
      return selector === ":popover-open" ? this.hasAttribute("data-test-open") : matches.call(this, selector);
    });
  });

  afterEach(() => {
    stopWatching?.();
    stopWatching = undefined;
    vi.restoreAllMocks();
  });

  // 閉じるボタンのツールチップ（正常系）
  test("modal_frame_when_close_title", async () => {
    // 実行
    render(<ModalFrame title="変更履歴" closeLabel="変更履歴を閉じる" onClose={vi.fn()}><p>中身</p></ModalFrame>);
    // 検証
    expect(await screen.findByRole("button", { name: "変更履歴を閉じる" })).toHaveAttribute("data-tooltip", "閉じる（Esc）");
    expect(screen.getByRole("button", { name: "変更履歴を閉じる" })).toHaveAttribute("aria-keyshortcuts", "Escape");
  });

  // 手前に部品がある間の Esc では閉じない（正常系）
  test.each([
    { name: "native_dialog", overlay: <dialog open /> },
    { name: "term_tip", overlay: <div id="term-tip" data-test-open /> },
    { name: "button_tooltip", overlay: <div data-tooltip-layer data-escape="own" /> },
    { name: "footnote", overlay: <span className="mdmark-fn-ref is-open" /> },
    { name: "comment_popover", overlay: <div className="mdmark-comment-popover" /> },
  ])("modal_frame_when_overlay ($name)", async ({ overlay }) => {
    // 準備
    const onClose = vi.fn();
    const { rerender } = render(<ModalFrame title="詳細" onClose={onClose}>{overlay}</ModalFrame>);
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onClose).not.toHaveBeenCalled();
    // 実行（手前の部品を削除する）
    rerender(<ModalFrame title="詳細" onClose={onClose}>{null}</ModalFrame>);
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // 重ねたモーダルは手前のみを閉じる（正常系）
  test("modal_frame_when_overlay (modal_frame)", async () => {
    // 準備
    const outer = vi.fn();
    const inner = vi.fn();
    const { rerender } = render(<ModalFrame title="詳細" onClose={outer}><ModalFrame title="図の拡大" onClose={inner}><p>図</p></ModalFrame></ModalFrame>);
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(inner).toHaveBeenCalledTimes(1);
    expect(outer).not.toHaveBeenCalled();
    // 実行（手前のモーダルを削除する）
    rerender(<ModalFrame title="詳細" onClose={outer}>{null}</ModalFrame>);
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(outer).toHaveBeenCalledTimes(1);
  });

  // 上に重ねた確認ダイアログの Esc では閉じない（正常系）
  test("modal_frame_when_confirm_dialog", async () => {
    // 準備（ポータルに描くため、テストの環境の Provider ではなく画面と同じ Provider で包む）
    stopWatching = watchEscapeState();
    const onClose = vi.fn();
    const onResult = vi.fn();
    render(<MantineProvider theme={theme}><ConfirmDialogProvider><ModalFrame title="詳細" onClose={onClose}><Asker onResult={onResult} /></ModalFrame></ConfirmDialogProvider></MantineProvider>);
    await userEvent.click(screen.getByRole("button", { name: "確認する" }));
    await screen.findByText("入力を破棄しますか");
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await vi.waitFor(() => { expect(onResult).toHaveBeenCalledExactlyOnceWith(false); }, WAIT_TIMEOUT_MS);
    expect(onClose).not.toHaveBeenCalled();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
