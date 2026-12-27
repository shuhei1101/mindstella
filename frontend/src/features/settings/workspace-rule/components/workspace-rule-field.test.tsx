import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { WorkspaceRuleField } from "@/features/settings/workspace-rule/components/workspace-rule-field";
import { holdLibraries, releaseLibraries } from "@/testing/libraries";

// 本文は mdmark の配布物で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";
const R2 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| タスク | 完了の前に結果を記載する | D-2 |\n";

// 本文のコメントの範囲が読むレビュー中のコメントのために QueryClient で包んで描く
const renderField = (ui: ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

afterEach(() => { act(() => { releaseLibraries(); }); });

describe("WorkspaceRuleField", () => {
  // 保存待ちがあればその本文を描く（正常系）
  test.each([
    { name: "content", content: R1, staged: null, state: "file" as const, expected: "案は 3 つまで" },
    { name: "staged", content: R1, staged: R2, state: "file" as const, expected: "完了の前に結果を記載する" },
    { name: "missing", content: null, staged: null, state: "missing" as const, expected: "CLAUDE.local.md はありません。見出しの「編集する」から記載できます。" },
  ])("workspace_rule_field ($name)", async ({ content, staged, state, expected }) => {
    // 準備・実行
    renderField(<WorkspaceRuleField rule="local" state={state} linkTo={null} content={content} staged={staged} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} editing={false} onLeave={vi.fn()} />);
    // 検証
    await waitFor(() => { expect(document.body).toHaveTextContent(expected); });
  });

  const NOTES = { local: "このワークスペースのみに適用する決まりです。", workspace: "全てのワークスペースに適用する決まりです。" };
  const NOT_LINKED = "原本へのリンクではないファイルです。";
  const NOT_PLACED = "まだ配置されていません。";
  const NO_LOCAL = "CLAUDE.local.md はありません。";
  const BODY = "案は 3 つまで";

  // ルールと状態ごとに、説明・知らせ・空の表示を出す（正常系）
  test.each([
    { name: "workspace_linked", rule: "workspace" as const, state: "linked" as const, content: R1, staged: null, shown: [NOTES.workspace, BODY], alert: null },
    { name: "workspace_file", rule: "workspace" as const, state: "file" as const, content: R1, staged: null, shown: [NOT_LINKED, BODY], alert: null },
    { name: "workspace_broken", rule: "workspace" as const, state: "broken" as const, content: null, staged: null, shown: [NOTES.workspace], alert: "原本のファイルがありません: /x/rules.md" },
    { name: "workspace_missing", rule: "workspace" as const, state: "missing" as const, content: null, staged: null, shown: [NOTES.workspace, NOT_PLACED], alert: null },
    { name: "local_file", rule: "local" as const, state: "file" as const, content: R1, staged: null, shown: [NOTES.local, BODY], alert: null },
    { name: "local_broken", rule: "local" as const, state: "broken" as const, content: null, staged: null, shown: [NOTES.local], alert: "リンクの向き先のファイルがありません: /x/rules.md" },
    { name: "local_broken_staged", rule: "local" as const, state: "broken" as const, content: null, staged: R2, shown: [NOTES.local, "完了の前に結果を記載する"], alert: "リンクの向き先のファイルがありません: /x/rules.md" },
  ])("workspace_rule_field_when_state ($name)", async ({ rule, state, content, staged, shown, alert }) => {
    // 準備・実行
    renderField(<WorkspaceRuleField rule={rule} state={state} linkTo={state === "broken" ? "/x/rules.md" : null} content={content} staged={staged} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} editing={false} onLeave={vi.fn()} />);
    // 検証
    const texts = [NOTES.local, NOTES.workspace, NOT_LINKED, NOT_PLACED, NO_LOCAL, BODY, "完了の前に結果を記載する"];
    await waitFor(() => { expect(texts.filter((text) => document.body.textContent.includes(text)).sort()).toEqual([...shown].sort()); });
    expect(screen.queryByRole("alert")?.textContent ?? null).toBe(alert);
  });

  // 編集した本文を溜めて表示に戻す（正常系）
  test("workspace_rule_field_when_stage", async () => {
    // 準備
    const onStage = vi.fn<(input: { text: string; done: () => void }) => void>();
    const onLeave = vi.fn();
    renderField(<WorkspaceRuleField rule="local" state="file" linkTo={null} content={R1} staged={null} blocked={null} staging={false} onStage={onStage} onDiscard={vi.fn()} editing onLeave={onLeave} />);
    // 実行
    await userEvent.type(screen.getByRole("textbox", { name: "ローカルルールの本文" }), "| 資料 | 出典の URL を添える | D-3 |");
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
        await userEvent.type(screen.getByRole("textbox", { name: "ローカルルールの本文" }), "| 資料 |");
        await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
      },
    },
  ])("workspace_rule_field_when_unchanged ($name)", async ({ operate }) => {
    // 準備
    const onStage = vi.fn();
    const onLeave = vi.fn();
    renderField(<WorkspaceRuleField rule="local" state="file" linkTo={null} content={R1} staged={null} blocked={null} staging={false} onStage={onStage} onDiscard={vi.fn()} editing onLeave={onLeave} />);
    // 実行
    await operate();
    // 検証
    expect(onStage).not.toHaveBeenCalled();
    expect(onLeave).toHaveBeenCalledTimes(1);
  });

  // 書き込めない理由と取り消しを出す（正常系）
  test("workspace_rule_field_when_blocked", async () => {
    // 準備
    const onDiscard = vi.fn();
    renderField(<WorkspaceRuleField rule="local" state="file" linkTo={null} content={R1} staged={R2} blocked="溜めた後に CLAUDE.local.md が書き換わりました" staging={false} onStage={vi.fn()} onDiscard={onDiscard} editing={false} onLeave={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "編集を取り消す" }));
    // 検証
    expect(screen.getByRole("alert")).toHaveTextContent("溜めた後に CLAUDE.local.md が書き換わりました");
    expect(onDiscard).toHaveBeenCalledTimes(1);
  });

  // 適用していない入力があるかを知らせる（正常系）
  test("workspace_rule_field_when_dirty", async () => {
    // 準備
    const onDirtyChange = vi.fn<(dirty: boolean) => void>();
    renderField(<WorkspaceRuleField rule="local" state="file" linkTo={null} content={R1} staged={null} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} onDirtyChange={onDirtyChange} editing onLeave={vi.fn()} />);
    // 実行
    await userEvent.type(screen.getByRole("textbox", { name: "ローカルルールの本文" }), "|");
    await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onDirtyChange.mock.calls).toEqual([[true], [false]]);
  });

  // 入力中の本文を使用する側が持つ（正常系）
  test("workspace_rule_field_when_draft", async () => {
    // 準備
    const onDraftChange = vi.fn<(draft: string | null) => void>();
    renderField(<WorkspaceRuleField rule="local" state="file" linkTo={null} content={R1} staged={null} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} editing onLeave={vi.fn()} draft={R2} onDraftChange={onDraftChange} />);
    const input = screen.getByRole("textbox", { name: "ローカルルールの本文" });
    // 実行
    expect(input).toHaveValue(R2);
    await userEvent.type(input, "|");
    await userEvent.click(screen.getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onDraftChange.mock.calls).toEqual([[`${R2}|`], [null]]);
  });

  // mdmark を待つ間は読み込み中の表示を出し、編集もできる（正常系）
  test("workspace_rule_field_when_library_loading", () => {
    // 準備
    holdLibraries(["mdmark"]);
    const field = (editing: boolean) => (
      <QueryClientProvider client={new QueryClient()}>
        <WorkspaceRuleField rule="local" state="file" linkTo={null} content={R1} staged={null} blocked={null} staging={false} onStage={vi.fn()} onDiscard={vi.fn()} editing={editing} onLeave={vi.fn()} />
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
    expect(screen.getByRole("textbox", { name: "ローカルルールの本文" })).toHaveValue(R1);
    expect(screen.queryByRole("status")).toBeNull();
  });
});
