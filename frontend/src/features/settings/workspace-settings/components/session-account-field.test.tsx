import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { type AccountRestartRequest, SessionAccountField } from "@/features/settings/workspace-settings/components/session-account-field";
import { ConfirmDialogProvider } from "@/shared/components/confirm-dialog";

describe("SessionAccountField", () => {
  // 切り替えて受け付けられたらフォームを閉じる（正常系）
  test("session_account_field", async () => {
    // 準備
    const onRestart = vi.fn(({ onAccepted }: { request: AccountRestartRequest; onAccepted: () => void }) => { onAccepted(); });
    render(<SessionAccountField account="/a" specified={false} restarting={false} error={null} switchFailure={null} onRestart={onRestart} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "アカウント切り替え" }));
    await userEvent.type(screen.getByRole("textbox", { name: "切り替え先のアカウント" }), "~/b");
    await userEvent.click(screen.getByRole("button", { name: "再起動" }));
    // 検証
    expect(onRestart).toHaveBeenCalledWith({ request: { account: "~/b", resume: false }, onAccepted: expect.any(Function) as unknown });
    expect(screen.queryByRole("textbox", { name: "切り替え先のアカウント" })).toBeNull();
  });

  // セッションが無ければ「なし」で切り替えを押せない（正常系）
  test("session_account_field_when_no_session", () => {
    // 準備・実行
    render(<SessionAccountField account={null} specified={false} restarting={false} error={null} switchFailure={null} onRestart={vi.fn()} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 検証
    expect(screen.getByText("なし")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "アカウント切り替え" })).toBeDisabled();
  });

  // 切り替え先が空なら再起動の押せない理由を出す（異常系）
  test("session_account_field_when_account_empty", async () => {
    // 準備
    const onRestart = vi.fn();
    render(<SessionAccountField account="/a" specified={false} restarting={false} error={null} switchFailure={null} onRestart={onRestart} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    await userEvent.click(screen.getByRole("button", { name: "アカウント切り替え" }));
    await userEvent.type(screen.getByRole("textbox", { name: "切り替え先のアカウント" }), "   ");
    const restart = screen.getByRole("button", { name: "再起動" });
    // 実行
    await userEvent.click(restart);
    // 検証
    expect(restart).toHaveAttribute("aria-disabled", "true");
    expect(restart).not.toBeDisabled();
    expect(restart).toHaveAttribute("title", "切り替え先のアカウントを入力してください");
    expect(onRestart).not.toHaveBeenCalled();
  });

  // 切り替えの失敗を警告で出す（異常系）
  test("session_account_field_when_switch_failed", () => {
    // 準備・実行
    render(<SessionAccountField account="/a" specified={true} restarting={false} error={null} switchFailure="~/b を借りられなかった" onRestart={vi.fn()} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 検証
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("切り替え先のアカウントを借りられなかったため、前のアカウントで起動しました。");
    expect(alert).toHaveTextContent("~/b を借りられなかった");
  });

  // 確認して新規の会話で再起動を依頼する（正常系）
  test("session_account_field_new_conversation", async () => {
    // 準備
    const onRestart = vi.fn();
    render(<SessionAccountField account="/a" specified={false} restarting={false} error={null} switchFailure={null} onRestart={onRestart} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "新規の会話で再起動" }));
    const dialog = await screen.findByRole("dialog");
    const title = dialog.textContent;
    await userEvent.click(within(dialog).getByRole("button", { name: "新規の会話で再起動" }));
    // 検証
    expect(title).toContain("新規の会話で再起動しますか");
    expect(onRestart).toHaveBeenCalledTimes(1);
    expect(onRestart).toHaveBeenCalledWith({ request: { account: null, resume: false }, onAccepted: expect.any(Function) as unknown });
  });

  // 確認をキャンセルすれば依頼しない（正常系）
  test("session_account_field_new_conversation_cancel", async () => {
    // 準備
    const onRestart = vi.fn();
    const onClearError = vi.fn();
    render(<SessionAccountField account="/a" specified={false} restarting={false} error={null} switchFailure={null} onRestart={onRestart} onClearError={onClearError} />, { wrapper: ConfirmDialogProvider });
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "新規の会話で再起動" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onRestart).not.toHaveBeenCalled();
    expect(onClearError).toHaveBeenCalledTimes(1);
  });

  // 待つ間の表示を押したボタンに出し、両方を押せなくする（正常系）
  test.each([
    { name: "new_conversation", pressRenew: true, busy: "true", label: "アカウント切り替え" },
    { name: "none", pressRenew: false, busy: "false", label: "再起動中" },
  ])("session_account_field_when_restarting_by_trigger ($name)", async ({ pressRenew, busy, label }) => {
    // 準備
    const field = (restarting: boolean) => <SessionAccountField account="/a" specified={false} restarting={restarting} error={null} switchFailure={null} onRestart={vi.fn()} onClearError={vi.fn()} />;
    const { rerender } = render(field(false), { wrapper: ConfirmDialogProvider });
    if (pressRenew) {
      await userEvent.click(screen.getByRole("button", { name: "新規の会話で再起動" }));
      await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "新規の会話で再起動" }));
    }
    // 実行
    rerender(field(true));
    // 検証
    const renew = screen.getByRole("button", { name: "新規の会話で再起動" });
    expect(renew).toHaveAttribute("aria-busy", busy);
    expect(renew).toBeDisabled();
    expect(screen.getByRole("button", { name: label })).toBeDisabled();
    // 実行（再起動が終わった後に再び再起動の途中になる）
    rerender(field(false));
    rerender(field(true));
    // 検証
    expect(screen.getByRole("button", { name: "再起動中" })).toBeDisabled();
  });

  // 断られた理由をボタンの下に出す（異常系）
  test("session_account_field_when_refused", () => {
    // 準備・実行
    render(<SessionAccountField account="/a" specified={false} restarting={false} error="停止の途中のため再起動できません" switchFailure={null} onRestart={vi.fn()} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 検証
    expect(screen.getByRole("alert")).toHaveTextContent("停止の途中のため再起動できません");
  });

  // セッションが無ければ新規の会話での再起動も押せない（正常系）
  test("session_account_field_new_conversation_when_no_session", () => {
    // 準備・実行
    render(<SessionAccountField account={null} specified={false} restarting={false} error={null} switchFailure={null} onRestart={vi.fn()} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 検証
    expect(screen.getByRole("button", { name: "新規の会話で再起動" })).toBeDisabled();
  });

  // 切り替え先のアカウントに必須のマーカーを付ける（正常系）
  test("session_account_field_when_required", async () => {
    // 準備
    render(<SessionAccountField account="/a" specified={false} restarting={false} error={null} switchFailure={null} onRestart={vi.fn()} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "アカウント切り替え" }));
    // 検証
    const input = screen.getByRole("textbox", { name: "切り替え先のアカウント" });
    expect(input).toHaveAttribute("required");
    expect([...document.querySelectorAll(`label[for="${input.id}"] [aria-hidden="true"]`)].map((element) => element.textContent.trim())).toEqual(["*"]);
  });
});
