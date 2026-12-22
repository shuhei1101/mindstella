import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { VoiceCancelDialog } from "@/shared/components/voice-cancel-dialog";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

describe("VoiceCancelDialog", () => {
  // 開いたら「キャンセル」へフォーカスを移し、確定したときだけ onConfirm を呼ぶ（正常系）
  test("voice_cancel_dialog", async () => {
    for (const operation of ["confirm", "cancel", "escape", "outside"] as const) {
      // 準備
      const onOpenChange = vi.fn();
      const onConfirm = vi.fn();
      const { unmount } = render(<VoiceCancelDialog open onOpenChange={onOpenChange} onConfirm={onConfirm} />);
      const dialog = await screen.findByRole("dialog", { name: "録音を取り消しますか" });
      // 検証
      expect(dialog).toHaveAccessibleDescription("話した内容は文字起こしせずに破棄します。");
      await vi.waitFor(() => expect(within(dialog).getByRole("button", { name: "キャンセル" })).toHaveFocus(), WAIT_TIMEOUT_MS);
      // 実行
      if (operation === "confirm") await userEvent.click(within(dialog).getByRole("button", { name: "録音を取り消す" }));
      if (operation === "cancel") await userEvent.click(within(dialog).getByRole("button", { name: "キャンセル" }));
      if (operation === "escape") await userEvent.keyboard("{Escape}");
      if (operation === "outside") await userEvent.click(document.body);
      // 検証
      if (operation === "confirm") expect(onConfirm).toHaveBeenCalledTimes(1);
      if (operation === "cancel" || operation === "escape") {
        expect(onOpenChange.mock.calls[0]?.[0]).toBe(false);
        expect(onConfirm).not.toHaveBeenCalled();
      }
      if (operation === "outside") {
        expect(onOpenChange).not.toHaveBeenCalled();
        expect(onConfirm).not.toHaveBeenCalled();
      }
      unmount();
    }
  });
});
