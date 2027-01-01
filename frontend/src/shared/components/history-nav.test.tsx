import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { HistoryNav } from "@/shared/components/history-nav";

describe("HistoryNav", () => {
  // 押した向きを知らせ、履歴の端の向きは理由を出して知らせない（正常系）
  test.each([
    { name: "middle", canBack: true, canForward: true, back: "", forward: "" },
    { name: "head", canBack: false, canForward: true, back: "前の項目はありません", forward: "" },
    { name: "tail", canBack: true, canForward: false, back: "", forward: "次の項目はありません" },
    { name: "single", canBack: false, canForward: false, back: "前の項目はありません", forward: "次の項目はありません" },
  ])("history_nav ($name)", async ({ canBack, canForward, back, forward }) => {
    // 準備
    const user = userEvent.setup();
    const onBack = vi.fn();
    const onForward = vi.fn();
    render(<HistoryNav canBack={canBack} canForward={canForward} onBack={onBack} onForward={onForward} />);
    const backButton = screen.getByRole("button", { name: "前の項目へ戻る" });
    const forwardButton = screen.getByRole("button", { name: "次の項目へ進む" });
    // 実行
    await user.click(backButton);
    await user.click(forwardButton);
    // 検証
    expect(onBack).toHaveBeenCalledTimes(canBack ? 1 : 0);
    expect(onForward).toHaveBeenCalledTimes(canForward ? 1 : 0);
    expect(backButton).toHaveAccessibleDescription(back);
    expect(forwardButton).toHaveAccessibleDescription(forward);
    expect(backButton).toHaveTextContent("←");
    expect(forwardButton).toHaveTextContent("→");
  });

  // 見出しの並びの間隔を適用するため、2 つのボタンを囲む要素を描かない（正常系）
  test("history_nav_when_no_wrapper", () => {
    // 実行
    const { container } = render(<div data-testid="row"><HistoryNav canBack canForward onBack={vi.fn()} onForward={vi.fn()} /></div>);
    // 検証
    const row = container.querySelector('[data-testid="row"]');
    expect(screen.getByRole("button", { name: "前の項目へ戻る" }).parentElement).toBe(row);
    expect(screen.getByRole("button", { name: "次の項目へ進む" }).parentElement).toBe(row);
  });
});
