import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { SessionStatusBanner, type SessionStatus } from "@/shared/components/session-status-banner";

describe("SessionStatusBanner", () => {
  // 状態ごとの役割と文言を出す（正常系）
  test.each<{ name: string; status: SessionStatus; role: string | null; text: string }>([
    { name: "restarting", status: { kind: "restarting", waiting: 2 }, role: "status", text: "送信したコメント 2 件は、準備ができてから入力します。" },
    { name: "failed", status: { kind: "failed", reason: "空いたアカウントがありません。", retrying: false }, role: "alert", text: "空いたアカウントがありません。" },
    { name: "retrying", status: { kind: "failed", reason: "空いたアカウントがありません。", retrying: true }, role: "alert", text: "再起動中" },
    { name: "launch_record_missing", status: { kind: "launch_record_missing" }, role: "alert", text: "追加の MCP とプラグインの記録がありません" },
    { name: "running", status: { kind: "running" }, role: null, text: "" },
  ])("session_status_banner: $name", ({ status, role, text }) => {
    // 実行
    const { container } = render(<SessionStatusBanner status={status} onRestart={vi.fn()} onClose={vi.fn()} />);
    // 検証
    expect(container.firstElementChild?.getAttribute("role") ?? null).toBe(role);
    expect(container.textContent).toContain(text);
  });

  // 「再起動中」の間は押せない（正常系）
  test("session_status_banner_when_retrying", () => {
    // 実行
    render(<SessionStatusBanner status={{ kind: "failed", reason: "x", retrying: true }} onRestart={vi.fn()} onClose={vi.fn()} />);
    // 検証
    expect(screen.getByRole("button", { name: /再起動中/ })).toBeDisabled();
  });

  // 再起動と閉じるを伝える（正常系）
  test("session_status_banner_when_clicked", async () => {
    // 準備
    const onRestart = vi.fn();
    const onClose = vi.fn();
    const { rerender } = render(<SessionStatusBanner status={{ kind: "failed", reason: "x", retrying: false }} onRestart={onRestart} onClose={onClose} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "再起動" }));
    rerender(<SessionStatusBanner status={{ kind: "launch_record_missing" }} onRestart={onRestart} onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: "警告を閉じる" }));
    // 検証
    expect(onRestart).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // クローズの見出し・本文・開き直しのボタンを出す（正常系）
  test.each<{ name: string; status: SessionStatus; role: string; texts: string[]; button: string; disabled: boolean }>([
    {
      name: "closed",
      status: { kind: "closed", reopening: false, error: null },
      role: "status",
      texts: ["クローズしています", "送信したコメントはスレッドに残ります。開き直した後にコメントを送信すると、MindStella のセッションが起動して取り込みます。"],
      button: "開き直す",
      disabled: false,
    },
    { name: "reopening", status: { kind: "closed", reopening: true, error: null }, role: "status", texts: ["クローズしています"], button: "開き直し中", disabled: true },
    {
      name: "reopen_failed",
      status: { kind: "closed", reopening: false, error: "project-index へつながりません" },
      role: "alert",
      texts: ["開き直せませんでした", "project-index へつながりません", "ワークスペースはクローズしたままです。"],
      button: "開き直す",
      disabled: false,
    },
  ])("session_status_banner_when_closed: $name", ({ status, role, texts, button, disabled }) => {
    // 実行
    render(<SessionStatusBanner status={status} onReopen={vi.fn()} />);
    // 検証
    const bar = screen.getByRole(role);
    expect(texts.filter((text) => !(bar.textContent ?? "").includes(text))).toEqual([]);
    expect(screen.getByRole("button", { name: button }).hasAttribute("disabled")).toBe(disabled);
  });

  // 開き直しを伝える（正常系）
  test("session_status_banner_when_reopen_clicked", async () => {
    // 準備
    const onReopen = vi.fn();
    render(<SessionStatusBanner status={{ kind: "closed", reopening: false, error: null }} onReopen={onReopen} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "開き直す" }));
    // 検証
    expect(onReopen).toHaveBeenCalledTimes(1);
  });
});
