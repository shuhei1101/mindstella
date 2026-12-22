import { render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, test } from "vitest";

import { ConfirmDialogProvider, useConfirmDialog } from "@/shared/components/confirm-dialog";

/** 押すと確認ダイアログを開き、答えを文字で描く部品 */
const Asker = () => {
  const confirm = useConfirmDialog();
  const [answer, setAnswer] = useState("");
  return (
    <>
      <button type="button" onClick={() => { void confirm({ title: "入力を破棄しますか？", confirmText: "破棄する", variant: "destructive" }).then((confirmed) => { setAnswer(String(confirmed)); }); }}>
        確認する
      </button>
      <output>{answer}</output>
    </>
  );
};

describe("ConfirmDialogProvider", () => {
  // 確定・取り消し・Esc・外側の押下で答えを返却する（正常系）
  test.each([
    { name: "confirm", operate: () => userEvent.click(screen.getByRole("button", { name: "破棄する" })), expected: "true" },
    { name: "cancel", operate: () => userEvent.click(screen.getByRole("button", { name: "キャンセル" })), expected: "false" },
    { name: "escape", operate: () => userEvent.keyboard("{Escape}"), expected: "false" },
    { name: "outside", operate: () => userEvent.click(document.querySelector(".mantine-Modal-overlay") ?? document.body), expected: "false" },
  ])("confirm_dialog_provider ($name)", async ({ operate, expected }) => {
    // 準備
    render(
      <ConfirmDialogProvider>
        <Asker />
      </ConfirmDialogProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "確認する" }));
    expect(await screen.findByRole("dialog", { name: "入力を破棄しますか？" })).toBeVisible();
    // 実行
    await operate();
    // 検証
    expect(await screen.findByText(expected)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("useConfirmDialog", () => {
  // Provider の外で呼ぶとエラーにする（異常系）
  test("use_confirm_dialog_when_outside", () => {
    // 実行・検証
    expect(() => renderHook(() => useConfirmDialog())).toThrow("useConfirmDialog は ConfirmDialogProvider の中で呼んでください");
  });
});
