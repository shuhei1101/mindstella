import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ModalFrame } from "@/shared/components/modal-frame";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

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
    { name: "button", operation: "button", closeOnClickOutside: true, calls: 1 },
    { name: "escape", operation: "escape", closeOnClickOutside: true, calls: 1 },
    { name: "outside", operation: "outside", closeOnClickOutside: true, calls: 1 },
    { name: "outside_disabled", operation: "outside", closeOnClickOutside: false, calls: 0 },
  ])("modal_frame_when_close[$name]", async ({ operation, closeOnClickOutside, calls }) => {
    // 準備
    const onClose = vi.fn();
    render(<ModalFrame title="変更履歴" closeLabel="閉じる" onClose={onClose} modalProps={{ closeOnClickOutside }}><p>中身</p></ModalFrame>);
    const dialog = await screen.findByRole("dialog", { name: "変更履歴" });
    // 実行
    if (operation === "button") await userEvent.click(within(dialog).getByRole("button", { name: "閉じる" }));
    if (operation === "escape") await userEvent.keyboard("{Escape}");
    if (operation === "outside") await userEvent.click(document.querySelector(".mantine-Modal-overlay") ?? document.body);
    // 検証
    expect(onClose).toHaveBeenCalledTimes(calls);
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
});
