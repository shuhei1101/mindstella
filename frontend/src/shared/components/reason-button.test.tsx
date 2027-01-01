import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ReasonButton } from "@/shared/components/reason-button";

describe("ReasonButton", () => {
  // 押せる間は名前をツールチップに出し、押すと知らせる（正常系）
  test("reason_button", async () => {
    // 準備
    const onPress = vi.fn();
    render(<ReasonButton label="場所を表示する" reason={null} onPress={onPress}>→</ReasonButton>);
    const button = screen.getByRole("button", { name: "場所を表示する" });
    // 実行
    await userEvent.click(button);
    // 検証
    expect(onPress).toHaveBeenCalledTimes(1);
    expect(button).toHaveAttribute("data-tooltip", "場所を表示する");
    expect(button).not.toHaveAttribute("aria-disabled");
    expect(button).not.toHaveAttribute("aria-describedby");
  });

  // 押せない間もフォーカスを受け、理由をツールチップと読み上げの説明に出し、押しても知らせない（正常系）
  test("reason_button_when_reason", async () => {
    // 準備
    const user = userEvent.setup();
    const onPress = vi.fn();
    render(<ReasonButton label="場所を表示する" reason="一覧に表示されていません。" onPress={onPress}>→</ReasonButton>);
    const button = screen.getByRole("button", { name: "場所を表示する" });
    // 実行
    await user.tab();
    await user.keyboard("{Enter}");
    await user.click(button);
    // 検証
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).not.toBeDisabled();
    expect(button).toHaveAttribute("data-tooltip", "一覧に表示されていません。");
    expect(button).toHaveAccessibleDescription("一覧に表示されていません。");
    expect(onPress).not.toHaveBeenCalled();
  });
});
