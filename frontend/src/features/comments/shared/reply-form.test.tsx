import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ReplyForm } from "@/features/comments/shared/reply-form";

// 「レビューに追加」の後のフォーカスの移動先（テストごとに書き換える）
const focusTarget = vi.hoisted((): { current: "input" | "submit" } => ({ current: "input" }));
vi.mock("@/shared/stores/prefs-store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/stores/prefs-store")>()),
  useFocusAfterAddTarget: () => focusTarget.current,
}));

describe("ReplyForm", () => {
  // 溜める（正常系）
  test("reply_form", async () => {
    // 準備
    const onSubmit = vi.fn();
    render(<ReplyForm thread="TH-1" body="案 A にする" status="idle" onSubmit={onSubmit} onInput={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("textbox"));
    await userEvent.keyboard("{Control>}{Enter}{/Control}");
    // 検証
    expect(onSubmit).toHaveBeenCalledWith({ thread: "TH-1", body: "案 A にする" });
    const submit = screen.getByRole("button", { name: "レビューに追加" });
    expect(submit).toHaveTextContent(/^$/);
    expect(submit).toHaveAttribute("data-tooltip", "レビューに追加（Ctrl+Enter）");
    expect(submit).toHaveAttribute("aria-keyshortcuts", "Control+Enter");
  });

  // 溜めている（正常系）
  test("reply_form_when_saving", () => {
    // 準備と実行
    render(<ReplyForm thread="TH-1" body="案 A にする" status="saving" onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 検証
    expect(screen.getByRole("textbox")).toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: /レビューに追加/ })).toBeDisabled();
  });

  // 音声入力の状態とイベント（正常系）
  test("reply_form_when_voice", async () => {
    // 準備
    const onVoiceDone = vi.fn();
    const onVoiceBlocked = vi.fn();
    const { rerender, container } = render(<ReplyForm thread="TH-1" body="案 A" status="idle" voice="recording" elapsed={5} levels={[0.5]} onVoiceDone={onVoiceDone} onVoiceBlocked={onVoiceBlocked} onSubmit={vi.fn()} onInput={vi.fn()} />);
    const hidden = screen.queryByRole("textbox");
    const bars = container.querySelectorAll('[data-part="voice-wave"][aria-hidden="true"] canvas').length;
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "挿入" }));
    await userEvent.click(screen.getByRole("button", { name: "送信" }));
    const elapsed = screen.getByText("0:05");
    rerender(<ReplyForm thread="TH-1" body="" status="idle" voice="disabled" voiceReason="理由" onVoiceDone={onVoiceDone} onVoiceBlocked={onVoiceBlocked} onSubmit={vi.fn()} onInput={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "音声で入力" }));
    // 検証
    expect([hidden, bars]).toEqual([null, 1]);
    expect(onVoiceDone.mock.calls).toEqual([["insert"], ["submit"]]);
    expect(elapsed).toBeTruthy();
    expect(onVoiceBlocked).toHaveBeenCalledTimes(1);
  });

  // 録音を始めたら「挿入」へ、終えたら入力欄の録音前の範囲へフォーカスを移す（正常系）
  test("reply_form_when_recording_ended", async () => {
    // 準備
    const props = { thread: "TH-1", body: "確認: でよい", status: "idle" as const, onSubmit: vi.fn(), onInput: vi.fn() };
    const { rerender } = render(<ReplyForm {...props} voice="idle" />);
    const textbox = screen.getByRole<HTMLTextAreaElement>("textbox");
    await userEvent.click(textbox);
    textbox.setSelectionRange(4, 4);
    // 実行
    rerender(<ReplyForm {...props} voice="recording" levels={[0.5]} />);
    const insertFocused = screen.getByRole("button", { name: "挿入" }) === document.activeElement;
    rerender(<ReplyForm {...props} voice="idle" />);
    // 検証
    const restored = screen.getByRole<HTMLTextAreaElement>("textbox");
    expect(insertFocused).toBe(true);
    expect(restored).toHaveFocus();
    expect([restored.selectionStart, restored.selectionEnd]).toEqual([4, 4]);
  });

  // 残っている録音の案内と、失敗の理由（正常系）
  test.each([
    { status: "idle" as const, detail: null, message: "残っている録音（0:42）があります。", hidden: "失敗の理由" },
    { status: "voice-failed" as const, detail: "失敗の理由", message: "失敗の理由", hidden: "残っている録音" },
  ])("reply_form_when_restored ($status)", ({ status, detail, message, hidden }) => {
    // 準備と実行
    render(<ReplyForm thread="TH-1" body="" status={status} detail={detail} voice="restored" elapsed={42} onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 検証
    expect(screen.getByRole("status")).toHaveTextContent(message);
    expect(screen.getByRole("status")).not.toHaveTextContent(hidden);
    expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual(["残っている録音を破棄", "挿入", "送信"]);
  });

  // 入力欄へ戻さない設定で、文字起こしの結果を送信した後は「レビューに追加」へフォーカスを移す（正常系）
  test("reply_form_when_sent_focus_submit", () => {
    // 準備
    focusTarget.current = "submit";
    const props = { thread: "TH-1", onSubmit: vi.fn(), onInput: vi.fn() };
    const { rerender } = render(<ReplyForm {...props} body="確認: " status="idle" voice="transcribing" />);
    // 実行
    rerender(<ReplyForm {...props} body="" status="sent" voice="idle" />);
    // 検証
    expect(screen.getByRole("button", { name: "レビューに追加" })).toHaveFocus();
    focusTarget.current = "input";
  });

  // 入力が空の間の「レビューに追加」は押せないがフォーカスを受け、押しても Ctrl+Enter でも溜めない（正常系）
  test("reply_form_when_empty", async () => {
    // 準備
    const onSubmit = vi.fn();
    render(<ReplyForm thread="TH-1" body="  " status="idle" onSubmit={onSubmit} onInput={vi.fn()} />);
    const submit = screen.getByRole("button", { name: "レビューに追加" });
    // 実行
    await userEvent.click(submit);
    await userEvent.click(screen.getByRole("textbox"));
    await userEvent.keyboard("{Control>}{Enter}{/Control}");
    // 検証
    expect(submit).toHaveAttribute("aria-disabled", "true");
    expect(submit).toBeEnabled();
    submit.focus();
    expect(submit).toHaveFocus();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  // 一時停止中のボタンとイベント（正常系）
  test("reply_form_when_paused", async () => {
    // 準備
    const onVoicePause = vi.fn();
    const onVoiceResume = vi.fn();
    const { rerender } = render(<ReplyForm thread="TH-1" body="" status="idle" voice="paused" levels={[0.5]} onSubmit={vi.fn()} onInput={vi.fn()} onVoicePause={onVoicePause} onVoiceResume={onVoiceResume} />);
    // 検証
    expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual(["録音を取り消す", "再開", "挿入", "送信"]);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "再開" }));
    rerender(<ReplyForm thread="TH-1" body="" status="idle" voice="recording" levels={[0.5]} onSubmit={vi.fn()} onInput={vi.fn()} onVoicePause={onVoicePause} onVoiceResume={onVoiceResume} />);
    await userEvent.click(screen.getByRole("button", { name: "一時停止" }));
    // 検証
    expect(onVoiceResume).toHaveBeenCalledTimes(1);
    expect(onVoicePause).toHaveBeenCalledTimes(1);
  });
});
