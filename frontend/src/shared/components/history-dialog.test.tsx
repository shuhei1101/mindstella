import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, test, vi } from "vitest";

import { HistoryDialog } from "@/shared/components/history-dialog";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

/** 「変更履歴」のボタンで開閉する画面 */
const Host = () => {
  const [open, setOpen] = useState(false);
  const close = (): void => { setOpen(false); };
  return (
    <>
      <button type="button" onClick={() => { setOpen(true); }}>変更履歴</button>
      {open ? <HistoryDialog points={[{ sel: "V-1", name: "1 回目", sub: "11/01 09:00", count: 1 }]} current="" onSelect={close} onClose={close} /> : null}
    </>
  );
};

describe("HistoryDialog", () => {
  // 時点を選ぶ（正常系）
  test("history_dialog", async () => {
    // 準備
    const onSelect = vi.fn();
    render(<HistoryDialog points={[{ sel: "V-1", name: "1 回目", sub: "11/01 09:00", count: 1 }]} current="" onSelect={onSelect} onClose={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /1 回目/ }));
    // 検証
    expect(onSelect).toHaveBeenCalledWith("V-1");
  });

  // 外部の変更のまとまりに札を付ける（正常系）
  test("history_dialog_when_external", () => {
    // 実行
    render(
      <HistoryDialog
        points={[
          { sel: "V-2", name: "答えを直した", sub: "11/02 09:00", count: 1 },
          { sel: "V-1", name: "ほかのセッションの書き込み", sub: "11/01 09:00", count: 1, external: true },
        ]}
        current=""
        onSelect={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    // 検証
    expect(screen.getByRole("button", { name: /答えを直した/ })).not.toHaveTextContent("外部の変更");
    expect(screen.getByRole("button", { name: /ほかのセッションの書き込み/ })).toHaveTextContent("外部の変更");
  });

  // 未読の行にマーカーを付け、すべて既読にするを押すとイベントを通知する（正常系）
  test("history_dialog_when_unread", async () => {
    // 準備
    const onMarkAllRead = vi.fn();
    render(
      <HistoryDialog
        points={[
          { sel: "V-2", name: "2 回目", sub: "11/02 09:00", count: 1, unread: false },
          { sel: "V-1", name: "1 回目", sub: "11/01 09:00", count: 1, unread: true },
        ]}
        current=""
        onSelect={vi.fn()}
        onClose={vi.fn()}
        onMarkAllRead={onMarkAllRead}
      />,
    );
    // 検証
    expect(screen.getByText("未読 1 件")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /1 回目/ })).toHaveTextContent("未読");
    expect(screen.getByRole("button", { name: /2 回目/ })).not.toHaveTextContent("未読");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "すべて既読にする" }));
    // 検証
    expect(onMarkAllRead).toHaveBeenCalledTimes(1);
  });

  // 未読が無ければすべて既読にするを押せない（正常系）
  test("history_dialog_when_all_read", () => {
    // 実行
    render(<HistoryDialog points={[{ sel: "V-1", name: "1 回目", sub: "11/01 09:00", count: 1, unread: false }]} current="" onSelect={vi.fn()} onClose={vi.fn()} onMarkAllRead={vi.fn()} />);
    // 検証
    expect(screen.getByText("未読はありません")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "すべて既読にする" })).toBeDisabled();
  });

  // どの閉じ方でも開いたボタンへフォーカスを戻す（正常系）
  test.each([
    { name: "close", operate: () => userEvent.click(screen.getByRole("button", { name: "変更履歴を閉じる" })) },
    { name: "escape", operate: () => userEvent.keyboard("{Escape}") },
    { name: "outside", operate: () => userEvent.click(document.querySelector(".mantine-Modal-overlay") ?? document.body) },
    { name: "row", operate: () => userEvent.click(screen.getByRole("button", { name: /1 回目/ })) },
  ])("history_dialog_when_closed ($name)", async ({ operate }) => {
    // 準備
    render(<Host />);
    await userEvent.click(screen.getByRole("button", { name: "変更履歴" }));
    await screen.findByRole("dialog", { name: "変更履歴" });
    // 実行
    await operate();
    // 検証
    await vi.waitFor(() => { expect(screen.getByRole("button", { name: "変更履歴" })).toHaveFocus(); }, WAIT_TIMEOUT_MS);
  });
});
