import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ReviewEditForm } from "@/features/comments/shared/review-edit-form";
import { ModalFrame } from "@/shared/components/modal-frame";

/** 修正の入力の共通の props */
const base = { id: "C-1", label: "TH-1 への返信", body: "確認: ", onBodyChange: vi.fn(), onSubmit: vi.fn(), onCancel: vi.fn() };

describe("ReviewEditForm", () => {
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
    // 検証: 「キャンセル」「修正」の代わりに一時停止と ✓（どちらも修正の入力の大きさ）
    expect(screen.queryByRole("button", { name: "修正" })).toBeNull();
    expect(screen.queryByRole("button", { name: "キャンセル" })).toBeNull();
    for (const name of ["一時停止", "文字起こし"]) expect(screen.getByRole("button", { name })).toHaveAttribute("data-size", "compact");
    // 実行
    await user.click(screen.getByRole("button", { name: "文字起こし" }));
    await user.click(screen.getByRole("button", { name: "一時停止" }));
    // 検証
    expect(onVoiceDone).toHaveBeenCalledTimes(1);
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
