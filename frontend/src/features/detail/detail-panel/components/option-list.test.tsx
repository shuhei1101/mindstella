import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { OptionList, type OptionChoice } from "@/features/detail/detail-panel/components/option-list";
import type { Option } from "@/shared/core/records";
import classes from "@/features/detail/detail-panel/components/option-list.module.css";

// 案 A・B を持つ未決定の検討事項の案
const OPTIONS: Option[] = [
  { key: "A", content: "案 A の中身" },
  { key: "B", content: "案 B の中身" },
];

/** 案の記号のカードを返却する（記号の読み上げ「案 {記号}」を持つカード） */
const cardOf = (key: string): HTMLElement => {
  const label = screen.getByText((_, element) => element?.textContent === `案 ${key}` && element.tagName === "SPAN");
  const card = label.closest<HTMLElement>(`.${String(classes.card)}`);
  if (card === null) throw new Error(`案 ${key} のカードがありません`);
  return card;
};

describe("OptionList", () => {
  // 「選択」のトグルで案を選ぶ（正常系）
  test("option_list_when_choose", async () => {
    // 準備
    const user = userEvent.setup();
    const onChoose = vi.fn<(choice: OptionChoice) => void>();
    render(<OptionList options={OPTIONS} previous={null} onChoose={onChoose} />);
    const toggle = within(cardOf("B")).getByRole("button", { name: "案 B を選ぶ" });
    // 検証
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    // 実行
    await user.click(toggle);
    // 検証
    expect(onChoose).toHaveBeenCalledTimes(1);
    expect(onChoose).toHaveBeenCalledWith({ key: "B" });
  });

  // 送信前の選択は破線の枠線で、トグルをもう一度押すと取り消す（正常系）
  test("option_list_when_chosen", async () => {
    // 準備
    const user = userEvent.setup();
    const onCancelChoice = vi.fn<() => void>();
    render(<OptionList options={OPTIONS} previous={null} choice={{ key: "B" }} onChoose={vi.fn()} onCancelChoice={onCancelChoice} />);
    const card = cardOf("B");
    const toggle = within(card).getByRole("button", { name: "案 B を選んでいます（未送信）" });
    // 検証
    expect(card).not.toHaveAttribute("data-sent");
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(within(card).queryByRole("textbox")).not.toBeInTheDocument();
    expect(within(card).queryByText("選択済み")).not.toBeInTheDocument();
    // 実行
    await user.click(toggle);
    // 検証
    expect(onCancelChoice).toHaveBeenCalledTimes(1);
  });

  // 送信済みの選択は実線で、トグルを押せない（正常系）
  test("option_list_when_sent", () => {
    // 準備・実行
    render(<OptionList options={OPTIONS} previous={null} choice={{ key: "B", sent: true }} onChoose={vi.fn()} onCancelChoice={vi.fn()} />);
    const card = cardOf("B");
    // 検証
    expect(card).toHaveAttribute("data-sent");
    expect(within(card).getByRole("button", { name: "案 B を選んでいます（送信済み）" })).toBeDisabled();
    expect(within(cardOf("A")).getByRole("button", { name: "案 A を選ぶ" })).toBeEnabled();
  });

  // onChoose を渡さないときと、選べる案の記号に無いカードはトグルを出さない（正常系）
  test.each([
    { name: "no_on_choose", props: { previous: null }, chooseA: false },
    { name: "choosable_keys", props: { previous: OPTIONS, onChoose: vi.fn(), choosableKeys: new Set(["A"]) }, chooseA: true },
  ])("option_list_when_not_choosable ($name)", ({ props, chooseA }) => {
    // 準備・実行
    render(<OptionList options={OPTIONS} {...props} />);
    // 検証
    expect(within(cardOf("B")).queryByRole("button", { name: /を選/ })).not.toBeInTheDocument();
    expect(within(cardOf("A")).queryByRole("button", { name: "案 A を選ぶ" }) !== null).toBe(chooseA);
  });
});
