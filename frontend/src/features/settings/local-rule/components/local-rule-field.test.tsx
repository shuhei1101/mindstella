import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { LocalRuleField } from "@/features/settings/local-rule/components/local-rule-field";

// 本文は mdmark の配布物で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";
const R2 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| タスク | 完了の前に結果を記載する | D-2 |\n";

describe("LocalRuleField", () => {
  // 保存待ちがあればその本文を描く（正常系）
  test.each([
    { name: "content", content: R1, staged: null, expected: "案は 3 つまで" },
    { name: "staged", content: R1, staged: R2, expected: "完了の前に結果を記載する" },
    { name: "missing", content: null, staged: null, expected: "CLAUDE.md はありません。" },
  ])("local_rule_field ($name)", async ({ content, staged, expected }) => {
    // 準備・実行
    render(<LocalRuleField content={content} staged={staged} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} />);
    // 検証
    await waitFor(() => { expect(document.body).toHaveTextContent(expected); });
  });

  // 編集した本文を溜めて表示に戻す（正常系）
  test("local_rule_field_when_stage", async () => {
    // 準備
    const onStage = vi.fn<(text: string, done: () => void) => void>();
    render(<LocalRuleField content={R1} staged={null} blocked={null} staging={false} onStage={onStage} onDiscard={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "編集" }));
    // 実行
    await userEvent.type(screen.getByRole("textbox", { name: "ローカルルールの本文" }), "| 資料 | 出典の URL を添える | D-3 |");
    await userEvent.click(screen.getByRole("button", { name: "適用" }));
    act(() => { onStage.mock.calls[0]?.[1](); });
    // 検証
    expect(onStage).toHaveBeenCalledTimes(1);
    expect(onStage.mock.calls[0]?.[0]).toBe("| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n| 資料 | 出典の URL を添える | D-3 |");
    expect(screen.queryByRole("textbox", { name: "ローカルルールの本文" })).toBeNull();
  });

  // 変えずに適用すると溜めない（正常系）
  test.each([
    {
      name: "apply_unchanged",
      operate: async () => {
        await userEvent.click(screen.getByRole("button", { name: "適用" }));
      },
    },
    {
      name: "cancel",
      operate: async () => {
        await userEvent.type(screen.getByRole("textbox", { name: "ローカルルールの本文" }), "| 資料 |");
        await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
      },
    },
  ])("local_rule_field_when_unchanged ($name)", async ({ operate }) => {
    // 準備
    const onStage = vi.fn();
    render(<LocalRuleField content={R1} staged={null} blocked={null} staging={false} onStage={onStage} onDiscard={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "編集" }));
    // 実行
    await operate();
    // 検証
    expect(onStage).not.toHaveBeenCalled();
    expect(screen.queryByRole("textbox", { name: "ローカルルールの本文" })).toBeNull();
  });

  // 書き込めない理由と取り消しを出す（正常系）
  test("local_rule_field_when_blocked", async () => {
    // 準備
    const onDiscard = vi.fn();
    render(<LocalRuleField content={R1} staged={R2} blocked="溜めた後に CLAUDE.md が書き換わりました" staging={false} onStage={vi.fn()} onDiscard={onDiscard} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "編集を取り消す" }));
    // 検証
    expect(screen.getByRole("alert")).toHaveTextContent("溜めた後に CLAUDE.md が書き換わりました");
    expect(onDiscard).toHaveBeenCalledTimes(1);
  });

  // 適用していない入力があるかを知らせる（正常系）
  test("local_rule_field_when_dirty", async () => {
    // 準備
    const onDirtyChange = vi.fn<(dirty: boolean) => void>();
    render(<LocalRuleField content={R1} staged={null} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} onDirtyChange={onDirtyChange} />);
    await userEvent.click(screen.getByRole("button", { name: "編集" }));
    // 実行
    await userEvent.type(screen.getByRole("textbox", { name: "ローカルルールの本文" }), "|");
    await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onDirtyChange.mock.calls).toEqual([[true], [false]]);
  });
});
