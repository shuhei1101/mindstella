import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { type AccountRestartRequest, SessionAccountField } from "@/features/settings/workspace-settings/components/session-account-field";
import { ConfirmDialogProvider } from "@/shared/components/confirm-dialog";

describe("SessionAccountField", () => {
  // 切り替えて受け付けられたらフォームを閉じる（正常系）
  test("session_account_field", async () => {
    // 準備
    const onRestart = vi.fn((_request: AccountRestartRequest, onAccepted: () => void) => { onAccepted(); });
    render(<SessionAccountField account="/a" specified={false} restarting={false} error={null} switchFailure={null} onRestart={onRestart} onClearError={vi.fn()} />, { wrapper: ConfirmDialogProvider });
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "アカウント切り替え" }));
    await userEvent.type(screen.getByLabelText("切り替え先のアカウント"), "~/b");
    await userEvent.click(screen.getByRole("button", { name: "再起動" }));
    // 検証
    expect(onRestart).toHaveBeenCalledWith({ account: "~/b", resume: false }, expect.any(Function));
    expect(screen.queryByLabelText("切り替え先のアカウント")).toBeNull();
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
    await userEvent.type(screen.getByLabelText("切り替え先のアカウント"), "   ");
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
});
