import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { SegmentedButtons } from "@/shared/components/segmented-buttons";

describe("SegmentedButtons", () => {
  // 押したボタンの値を通知する。選んでいるボタンも通知する（正常系）
  test.each([
    { name: "other", pressed: "原文の差分", value: "source" },
    { name: "current", pressed: "描いた結果", value: "rendered" },
  ])("segmented_buttons[$name]", async ({ pressed, value }) => {
    // 準備
    const onChange = vi.fn();
    render(
      <SegmentedButtons
        label="本文の差分の見せ方"
        items={[{ value: "rendered", label: "描いた結果" }, { value: "source", label: "原文の差分" }]}
        value="rendered"
        onChange={onChange}
      />,
    );
    const group = screen.getByRole("group", { name: "本文の差分の見せ方" });
    // 検証
    expect(within(group).getByRole("button", { name: "描いた結果" })).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: "原文の差分" })).toHaveAttribute("aria-pressed", "false");
    // 実行
    await userEvent.click(within(group).getByRole("button", { name: pressed }));
    // 検証
    expect(onChange.mock.calls).toEqual([[value]]);
  });

  // 件数とアイコンを指定した選択肢にのみ出す（正常系）
  test("segmented_buttons_when_count", () => {
    // 実行
    render(
      <SegmentedButtons
        label="表示"
        items={[{ value: "cards", label: "カード", icon: "cards", count: 0 }, { value: "table", label: "表" }]}
        value="cards"
        onChange={vi.fn()}
      />,
    );
    // 検証
    const [first, second] = screen.getAllByRole("button");
    expect(first).toHaveTextContent("カード0");
    expect(first?.querySelector("svg")).not.toBeNull();
    expect(second?.textContent).toBe("表");
    expect(second?.querySelector("svg")).toBeNull();
  });
});
