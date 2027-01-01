import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { DetailTabSwitch } from "@/shared/components/detail-tab-switch";

/** 描いたボタンの読み上げの名前（並びの順） */
const buttonNames = (): (string | null)[] => screen.getAllByRole("button").map((button) => button.getAttribute("aria-label"));

describe("DetailTabSwitch", () => {
  // 今のタブを押した状態にし、押したタブを知らせる（正常系）
  test.each([
    { tab: "main" as const, pressed: "本文", press: "関連", expected: "related" },
    { tab: "related" as const, pressed: "関連", press: "コメント", expected: "comments" },
    { tab: "comments" as const, pressed: "コメント", press: "本文", expected: "main" },
  ])("detail_tab_switch ($tab)", async ({ tab, pressed, press, expected }) => {
    // 準備
    const onTab = vi.fn();
    render(<DetailTabSwitch tab={tab} onTab={onTab} comments commentCount={0} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: press }));
    // 検証
    expect(screen.getByRole("group", { name: "詳細の表示" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { pressed: true }).map((button) => button.getAttribute("aria-label"))).toEqual([pressed]);
    expect(onTab).toHaveBeenCalledExactlyOnceWith(expected);
  });

  // 指定したタブだけを、決まった並びで描く（正常系）
  test.each([
    { name: "all", comments: true, keys: undefined, expected: ["本文", "関連", "コメント"] },
    { name: "without_comments", comments: false, keys: undefined, expected: ["本文", "関連"] },
    { name: "keys", comments: true, keys: ["comments", "main"] as const, expected: ["本文", "コメント"] },
  ])("detail_tab_switch_when_tabs ($name)", ({ comments, keys, expected }) => {
    // 実行
    render(<DetailTabSwitch tab="main" onTab={vi.fn()} comments={comments} commentCount={0} {...(keys === undefined ? {} : { keys })} />);
    // 検証
    expect(buttonNames()).toEqual(expected);
  });

  // 件数のバッジは 100 件以上を 99+ にし、名前は実数で伝える（正常系）
  test.each([
    { commentCount: 0, label: "コメント", badge: "" },
    { commentCount: 1, label: "コメント（1 件）", badge: "1" },
    { commentCount: 99, label: "コメント（99 件）", badge: "99" },
    { commentCount: 100, label: "コメント（100 件）", badge: "99+" },
  ])("detail_tab_switch_when_count ($commentCount)", ({ commentCount, label, badge }) => {
    // 実行
    render(<DetailTabSwitch tab="main" onTab={vi.fn()} comments commentCount={commentCount} />);
    // 検証
    const button = screen.getByRole("button", { name: label });
    expect(button.textContent).toBe(badge);
    expect(button).toHaveAttribute("data-tooltip", "コメント");
  });
});
