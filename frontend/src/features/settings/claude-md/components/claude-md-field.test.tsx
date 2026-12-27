import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ClaudeMdField } from "@/features/settings/claude-md/components/claude-md-field";
import { holdLibraries, releaseLibraries } from "@/testing/libraries";

// 本文は mdmark の配布物で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";
const R2 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| タスク | 完了の前に結果を記載する | D-2 |\n";

// 本文のコメントの範囲が読むレビュー中のコメントのために QueryClient で包んで描く
const renderField = (ui: ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

afterEach(() => { act(() => { releaseLibraries(); }); });

describe("ClaudeMdField", () => {
  // 保存待ちがあればその本文を描く（正常系）
  test.each([
    { name: "content", content: R1, staged: null, emptyText: null, expected: "案は 3 つまで" },
    { name: "staged", content: R1, staged: R2, emptyText: null, expected: "完了の前に結果を記載する" },
    { name: "empty", content: null, staged: null, emptyText: "CLAUDE.local.md はまだありません。", expected: "CLAUDE.local.md はまだありません。" },
    { name: "no_text", content: null, staged: null, emptyText: null, expected: null },
  ])("claude_md_field ($name)", async ({ content, staged, emptyText, expected }) => {
    // 準備・実行
    const { container } = renderField(<ClaudeMdField target="local-rule" name="CLAUDE.local.md" emptyText={emptyText} content={content} staged={staged} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} editing={false} onLeave={vi.fn()} />);
    // 検証
    if (expected === null) expect(container).toHaveTextContent(/^$/);
    else await waitFor(() => { expect(container).toHaveTextContent(expected); });
  });

  // 編集した本文を溜めて表示に戻す（正常系）
  test("claude_md_field_when_stage", async () => {
    // 準備
    const onStage = vi.fn<(input: { text: string; done: () => void }) => void>();
    const onLeave = vi.fn();
    renderField(<ClaudeMdField target="local-rule" name="CLAUDE.local.md" emptyText={null} content={R1} staged={null} blocked={null} staging={false} onStage={onStage} onDiscard={vi.fn()} editing onLeave={onLeave} />);
    // 実行
    await userEvent.type(screen.getByRole("textbox", { name: "CLAUDE.local.md の本文" }), "| 資料 | 出典の URL を添える | D-3 |");
    await userEvent.click(screen.getByRole("button", { name: "適用" }));
    act(() => { onStage.mock.calls[0]?.[0].done(); });
    // 検証
    expect(onStage).toHaveBeenCalledTimes(1);
    expect(onStage.mock.calls[0]?.[0].text).toBe("| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n| 資料 | 出典の URL を添える | D-3 |");
    expect(onLeave).toHaveBeenCalledTimes(1);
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
        await userEvent.type(screen.getByRole("textbox", { name: "CLAUDE.local.md の本文" }), "| 資料 |");
        await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
      },
    },
  ])("claude_md_field_when_unchanged ($name)", async ({ operate }) => {
    // 準備
    const onStage = vi.fn();
    const onLeave = vi.fn();
    renderField(<ClaudeMdField target="local-rule" name="CLAUDE.local.md" emptyText={null} content={R1} staged={null} blocked={null} staging={false} onStage={onStage} onDiscard={vi.fn()} editing onLeave={onLeave} />);
    // 実行
    await operate();
    // 検証
    expect(onStage).not.toHaveBeenCalled();
    expect(onLeave).toHaveBeenCalledTimes(1);
  });

  // 書き込めない理由と取り消しを出す（正常系）
  test("claude_md_field_when_blocked", async () => {
    // 準備
    const onDiscard = vi.fn();
    renderField(<ClaudeMdField target="local-rule" name="CLAUDE.local.md" emptyText={null} content={R1} staged={R2} blocked="溜めた後に CLAUDE.local.md が書き換わりました" staging={false} onStage={vi.fn()} onDiscard={onDiscard} editing={false} onLeave={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "編集を取り消す" }));
    // 検証
    expect(screen.getByRole("alert")).toHaveTextContent("溜めた後に CLAUDE.local.md が書き換わりました");
    expect(onDiscard).toHaveBeenCalledTimes(1);
  });

  // 適用していない入力があるかを知らせる（正常系）
  test("claude_md_field_when_dirty", async () => {
    // 準備
    const onDirtyChange = vi.fn<(dirty: boolean) => void>();
    renderField(<ClaudeMdField target="local-rule" name="CLAUDE.local.md" emptyText={null} content={R1} staged={null} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} onDirtyChange={onDirtyChange} editing onLeave={vi.fn()} />);
    // 実行
    await userEvent.type(screen.getByRole("textbox", { name: "CLAUDE.local.md の本文" }), "|");
    await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onDirtyChange.mock.calls).toEqual([[true], [false]]);
  });

  // 入力中の本文を使用する側が持つ（正常系）
  test("claude_md_field_when_draft", async () => {
    // 準備
    const onDraftChange = vi.fn<(draft: string | null) => void>();
    renderField(<ClaudeMdField target="local-rule" name="CLAUDE.local.md" emptyText={null} content={R1} staged={null} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} editing onLeave={vi.fn()} draft={R2} onDraftChange={onDraftChange} />);
    const input = screen.getByRole("textbox", { name: "CLAUDE.local.md の本文" });
    // 実行
    expect(input).toHaveValue(R2);
    await userEvent.type(input, "|");
    await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onDraftChange.mock.calls).toEqual([[`${R2}|`], [null]]);
  });

  // mdmark を待つ間は読み込み中の表示を出し、編集もできる（正常系）
  test("claude_md_field_when_library_loading", () => {
    // 準備
    holdLibraries(["mdmark"]);
    const field = (editing: boolean) => (
      <QueryClientProvider client={new QueryClient()}>
        <ClaudeMdField target="local-rule" name="CLAUDE.local.md" emptyText={null} content={R1} staged={null} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} editing={editing} onLeave={vi.fn()} />
      </QueryClientProvider>
    );
    // 実行
    const { rerender } = render(field(false));
    // 検証
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("案は 3 つまで");
    // 実行
    rerender(field(true));
    // 検証
    expect(screen.getByRole("textbox", { name: "CLAUDE.local.md の本文" })).toHaveValue(R1);
    expect(screen.queryByRole("status")).toBeNull();
  });
});
