import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ReviewEditForm } from "@/shared/components/review-edit-form";
import { ModalFrame } from "@/shared/components/modal-frame";

/** 修正の入力の共通の props */
const base = { id: "C-1", label: "TH-1 への返信", body: "確認: ", onBodyChange: vi.fn(), onSubmit: vi.fn(), onCancel: vi.fn() };

describe("ReviewEditForm", () => {
  // 入力した中身と、「修正」・Ctrl+Enter で確定した本文を使用する側へ通知する（正常系）
  test("review_edit_form", async () => {
    // 準備
    const user = userEvent.setup();
    const onBodyChange = vi.fn();
    const onSubmit = vi.fn();
    render(<ReviewEditForm {...base} id="C-1" body="案 A" onBodyChange={onBodyChange} onSubmit={onSubmit} />);
    // 実行
    await user.type(screen.getByRole("textbox"), "で");
    await user.click(screen.getByRole("button", { name: "修正" }));
    await user.type(screen.getByRole("textbox"), "{Control>}{Enter}{/Control}");
    // 検証
    expect(onBodyChange).toHaveBeenCalledExactlyOnceWith("案 Aで");
    expect(onSubmit.mock.calls).toEqual([[{ id: "C-1", body: "案 A" }], [{ id: "C-1", body: "案 A" }]]);
  });

  // 「キャンセル」を押すと、修正をやめたことを使用する側へ通知する（正常系）
  test("review_edit_form_when_cancel", async () => {
    // 準備
    const onCancel = vi.fn();
    render(<ReviewEditForm {...base} id="C-1" onCancel={onCancel} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onCancel).toHaveBeenCalledExactlyOnceWith("C-1");
  });

  // 変換を確定する Enter では通知しない（正常系）
  test("review_edit_form_when_composing", () => {
    // 準備
    const onSubmit = vi.fn();
    render(<ReviewEditForm {...base} body="案 A" onSubmit={onSubmit} />);
    // 実行
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter", ctrlKey: true, isComposing: true });
    // 検証
    expect(onSubmit).not.toHaveBeenCalled();
  });

  // 応答を待つ間は、Ctrl+Enter を押しても通知しない（正常系）
  test("review_edit_form_when_saving", async () => {
    // 準備
    const onSubmit = vi.fn();
    render(<ReviewEditForm {...base} body="案 A" saving onSubmit={onSubmit} />);
    // 実行
    await userEvent.type(screen.getByRole("textbox"), "{Control>}{Enter}{/Control}");
    // 検証
    expect(onSubmit).not.toHaveBeenCalled();
  });

  // 押せないマイクを押すと、録音を始めずに使用する側へ通知する（正常系）
  test("review_edit_form_when_voice_disabled", async () => {
    // 準備
    const onVoiceStart = vi.fn();
    const onVoiceBlocked = vi.fn();
    render(<ReviewEditForm {...base} voice="disabled" voiceReason="理由" onVoiceStart={onVoiceStart} onVoiceBlocked={onVoiceBlocked} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "音声で入力" }));
    // 検証
    expect(onVoiceBlocked).toHaveBeenCalledTimes(1);
    expect(onVoiceStart).not.toHaveBeenCalled();
  });

  // マイクのボタンと録音中の切り替え（正常系）
  test("review_edit_form_voice", async () => {
    // 準備
    const user = userEvent.setup();
    const onVoiceStart = vi.fn();
    const onVoiceDone = vi.fn();
    const onVoiceCancel = vi.fn();
    const onVoicePause = vi.fn();
    const onVoiceResume = vi.fn();
    const handlers = { onVoiceStart, onVoiceDone, onVoiceCancel, onVoicePause, onVoiceResume };
    const { rerender } = render(<ReviewEditForm {...base} {...handlers} voice="idle" />);
    // 実行
    await user.click(screen.getByRole("button", { name: "音声で入力" }));
    // 検証
    expect(onVoiceStart).toHaveBeenCalledTimes(1);
    // 準備
    rerender(<ReviewEditForm {...base} {...handlers} voice="recording" elapsed={3} levels={[0.5]} />);
    // 検証: 「キャンセル」の代わりに一時停止と「挿入」を出し、右端は録音を終える「修正」にする
    expect(screen.queryByRole("button", { name: "キャンセル" })).toBeNull();
    expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label") ?? button.textContent)).toEqual(["一時停止", "挿入", "修正"]);
    // 実行
    await user.click(screen.getByRole("button", { name: "挿入" }));
    await user.click(screen.getByRole("button", { name: "修正" }));
    await user.click(screen.getByRole("button", { name: "一時停止" }));
    // 検証
    expect(onVoiceDone.mock.calls).toEqual([["insert"], ["submit"]]);
    expect(onVoicePause).toHaveBeenCalledTimes(1);
    // 準備
    rerender(<ReviewEditForm {...base} {...handlers} voice="paused" elapsed={3} levels={[0.5]} />);
    // 実行
    await user.click(screen.getByRole("button", { name: "再開" }));
    await user.click(screen.getByRole("button", { name: "録音を取り消す" }));
    await user.click(within(await screen.findByRole("dialog", { name: "録音を取り消しますか" })).getByRole("button", { name: "録音を取り消す" }));
    // 検証
    expect(onVoiceResume).toHaveBeenCalledTimes(1);
    expect(onVoiceCancel).toHaveBeenCalledTimes(1);
    // 準備
    rerender(<ReviewEditForm {...base} {...handlers} body="確認: 案 A にする" voice="idle" voiceStatus="inserted" />);
    // 検証
    expect(screen.getByText("文字起こしの結果を挿入しました。")).toBeInTheDocument();
    // 準備
    rerender(<ReviewEditForm {...base} />);
    // 検証
    expect(screen.queryByRole("button", { name: "音声で入力" })).toBeNull();
    expect(screen.getByRole("button", { name: "修正" })).toBeInTheDocument();
  });

  // 「修正」で終えた文字起こし中のボタン（正常系）
  test("review_edit_form_when_transcribing", () => {
    // 準備と実行
    render(<ReviewEditForm {...base} voice="transcribing" finishing="submit" />);
    // 検証
    const buttons = screen.getAllByRole("button");
    expect(buttons).toHaveLength(3);
    for (const button of buttons) expect(button).toBeDisabled();
    expect(buttons[2]).toHaveAttribute("aria-busy", "true");
    expect(buttons[2]).toHaveAttribute("data-focus", "voice-busy");
  });

  // 残っている録音の案内と、失敗の理由（正常系）
  test.each([
    { voiceStatus: "idle" as const, voiceDetail: null, message: "残っている録音（0:42）があります。", hidden: "失敗の理由" },
    { voiceStatus: "voice-failed" as const, voiceDetail: "失敗の理由", message: "失敗の理由", hidden: "残っている録音" },
  ])("review_edit_form_when_restored ($voiceStatus)", ({ voiceStatus, voiceDetail, message, hidden }) => {
    // 準備と実行
    render(<ReviewEditForm {...base} voice="restored" elapsed={42} voiceStatus={voiceStatus} voiceDetail={voiceDetail} />);
    // 検証
    expect(screen.getByRole("status")).toHaveTextContent(message);
    expect(screen.getByRole("status")).not.toHaveTextContent(hidden);
    expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label") ?? button.textContent)).toEqual(["残っている録音を破棄", "挿入", "修正"]);
  });
});

describe("ReviewEditForm in a modal", () => {
  // モーダルの中の Esc は書き換えのみを捨てる（正常系）
  test("review_edit_form_when_escape_in_modal", async () => {
    // 準備
    const onCancel = vi.fn();
    const onClose = vi.fn();
    render(<ModalFrame title="詳細" onClose={onClose}><ReviewEditForm {...base} onCancel={onCancel} /></ModalFrame>);
    screen.getByRole("textbox").focus();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
  });
});
