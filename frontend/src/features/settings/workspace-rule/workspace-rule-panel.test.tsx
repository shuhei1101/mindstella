import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useEffect, useState, type ComponentProps } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { WorkspaceRulePanel as Panel } from "@/features/settings/workspace-rule/workspace-rule-panel";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { stubRule } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter } from "@/testing/render";

// 本文は mdmark の配布物で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

type PanelProps = ComponentProps<typeof Panel>;

/** 選んだタブと全画面を持つ、使用する側の代わり */
const WorkspaceRulePanel = (props: Omit<PanelProps, "view" | "onView">) => {
  const [view, setView] = useState<PanelProps["view"]>({ tab: "main", full: false });
  return (
    <>
      <button type="button" onClick={() => { setView((current) => ({ ...current, tab: "comments" })); }}>トップバーから開く</button>
      <Panel {...props} view={view} onView={setView} />
    </>
  );
};

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";

describe("WorkspaceRulePanel", () => {
  // ルールの本文を描き、見出しへフォーカスを移す（正常系）
  test.each([
    { rule: "local" as const, file: "CLAUDE.local.md", editable: true },
    { rule: "workspace" as const, file: "CLAUDE.md", editable: false },
  ])("workspace_rule_panel ($rule)", async ({ rule, file, editable }) => {
    // 準備
    stubRule({ rule, content: R1 });
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule={rule} onClose={vi.fn()} /> });
    // 検証
    await waitFor(() => { expect(screen.getByRole("complementary", { name: "ルール" })).toHaveTextContent("案は 3 つまで"); });
    expect(screen.getByRole("heading", { name: file })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "編集する" }) !== null).toBe(editable);
  });

  /** 使用する側と同じく、URL のルールを `key` と一緒に指定する */
  const SwitchedPanel = ({ onApi }: { onApi: (api: ReturnType<typeof usePreviewSearch>) => void }) => {
    const api = usePreviewSearch();
    useEffect(() => { onApi(api); });
    const { rule } = api.search;
    return rule === undefined ? null : <WorkspaceRulePanel key={rule} rule={rule} onClose={vi.fn()} />;
  };

  // 別のルールを開くときは、適用していない入力の破棄を確認する（正常系）
  test.each([
    { name: "canceled", press: "キャンセル", rule: "local" },
    { name: "discarded", press: "入力を破棄", rule: "workspace" },
  ])("workspace_rule_panel_when_other_rule ($name)", async ({ press, rule }) => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    server.use(http.get("*/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    const onApi = vi.fn<(api: ReturnType<typeof usePreviewSearch>) => void>();
    const { router } = await renderInPreviewRouter({ path: "/?rule=local", ui: <SwitchedPanel onApi={onApi} /> });
    await userEvent.type(await screen.findByRole("textbox", { name: "CLAUDE.local.md へのコメント" }), "書きかけ");
    await userEvent.click(await screen.findByRole("button", { name: "編集する" }));
    await userEvent.type(await screen.findByRole("textbox", { name: "ローカルルールの本文" }), "|");
    // 実行
    act(() => { onApi.mock.lastCall?.[0].setRule({ rule: "workspace" }); });
    await userEvent.click(within(await screen.findByRole("dialog", { name: "適用していない入力を破棄しますか" })).getByRole("button", { name: press }));
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ rule }); });
    if (rule === "local") {
      expect(screen.getByRole("textbox", { name: "ローカルルールの本文" })).toHaveValue(`${R1}|`);
      return;
    }
    await waitFor(() => { expect(screen.getByRole("heading", { name: "CLAUDE.md" })).toHaveFocus(); });
    expect(screen.queryByRole("textbox", { name: "ローカルルールの本文" })).toBeNull();
    expect(screen.getByRole("textbox", { name: "CLAUDE.md へのコメント" })).toHaveValue("");
  });

  // 書きかけのコメントを別のルールの入力欄に引き継がず、元のルールを開き直すと下書きから表示する（正常系）
  test("workspace_rule_panel_when_rule_switched_with_draft", async () => {
    // 準備
    const drafts: { target: string; body: string }[] = [];
    server.use(
      http.get("*/api/comments", () => HttpResponse.json({ items: [], drafts })),
      http.put("*/api/drafts", async ({ request }) => {
        drafts.push((await request.json()) as { target: string; body: string });
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const onApi = vi.fn<(api: ReturnType<typeof usePreviewSearch>) => void>();
    await renderInPreviewRouter({ path: "/?rule=local", ui: <SwitchedPanel onApi={onApi} /> });
    // 実行
    await userEvent.type(await screen.findByRole("textbox", { name: "CLAUDE.local.md へのコメント" }), "ローカルへの書きかけ");
    await userEvent.tab();
    act(() => { onApi.mock.lastCall?.[0].setRule({ rule: "workspace" }); });
    // 検証
    expect(await screen.findByRole("textbox", { name: "CLAUDE.md へのコメント" })).toHaveValue("");
    await waitFor(() => { expect(drafts).toMatchObject([{ target: "local-rule", body: "ローカルへの書きかけ" }]); });
    act(() => { onApi.mock.lastCall?.[0].setRule({ rule: "local" }); });
    await waitFor(() => { expect(screen.getByRole("textbox", { name: "CLAUDE.local.md へのコメント" })).toHaveValue("ローカルへの書きかけ"); });
  });

  // 見出しのパスのコピーのボタンは、状態に合うパスをコピーする（正常系）
  test.each([
    { name: "local", rule: "local" as const, reply: {}, copied: "/home/u/ws/CLAUDE.local.md" },
    { name: "linked", rule: "workspace" as const, reply: { link_to: "/repo/workspace-rules.md" }, copied: "/repo/workspace-rules.md" },
    { name: "missing", rule: "workspace" as const, reply: { state: "missing" as const, content: null, link_to: null }, copied: null },
  ])("workspace_rule_panel_when_copy_path ($name)", async ({ rule, reply, copied }) => {
    // 準備
    stubRule({ rule, ...reply });
    const user = userEvent.setup();
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule={rule} onClose={vi.fn()} /> });
    // 検証
    if (copied === null) {
      expect(await screen.findByText(/^まだ配置されていません。/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "パスをコピー" })).toBeNull();
      return;
    }
    await user.click(await screen.findByRole("button", { name: "パスをコピー" }));
    await waitFor(async () => { expect(await navigator.clipboard.readText()).toBe(copied); });
  });

  // 読み込めなければ知らせを出す（異常系）
  test("workspace_rule_panel_when_failed", async () => {
    // 準備
    server.use(
      http.get("*/api/rules/local", () =>
        HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "CLAUDE.local.md を参照できません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } }),
      ),
    );
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> });
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent("ルールを読み込めませんでした。ペインを閉じて、もう一度開いてください。");
    expect(screen.queryByRole("textbox", { name: "ローカルルールの本文" })).toBeNull();
  });

  // 閉じるボタンで onClose を呼ぶ（正常系）
  test("workspace_rule_panel_when_close", async () => {
    // 準備
    const onClose = vi.fn();
    await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule="local" onClose={onClose} /> });
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "ルールを閉じる" }));
    // 検証
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // 本文とコメントのタブを切り替え、コメントは表示しているルールへのものだけを出す（正常系）
  test("workspace_rule_panel_when_tabs", async () => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    server.use(
      http.get("*/api/comments", () =>
        HttpResponse.json({
          items: [
            { id: "C-1", thread: null, target: "local-rule", target_title: "CLAUDE.local.md", loc: null, body: "表の列を見直したい", created: "2026-11-01T00:01:00+00:00" },
            { id: "C-3", thread: null, target: "workspace-rule", target_title: "CLAUDE.md", loc: null, body: "全体の決まりを変えたい", created: "2026-11-01T00:03:00+00:00" },
            { id: "C-2", thread: null, target: "D-1", target_title: "D-1の題", loc: null, body: "案 A にする", created: "2026-11-01T00:02:00+00:00" },
          ],
          drafts: [],
        }),
      ),
    );
    await renderInPreviewRouter({ path: "/?rule=local", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "ルール" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    // 実行
    await userEvent.click(await within(pane).findByRole("button", { name: "コメント（1 件）" }));
    // 検証
    expect(within(pane).queryByRole("button", { name: /^関連/ })).toBeNull();
    await waitFor(() => { expect(pane).toHaveTextContent("表の列を見直したい"); });
    expect(pane).not.toHaveTextContent("案 A にする");
    expect(pane).not.toHaveTextContent("全体の決まりを変えたい");
    expect(pane).not.toHaveTextContent("案は 3 つまで");
  });

  // 見出しの「編集する」で入力を切り替える（正常系）
  test("workspace_rule_panel_when_edit", async () => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    await renderInPreviewRouter({ path: "/?rule=local", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "ルール" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    await userEvent.click(within(pane).getByRole("button", { name: "コメント" }));
    const edit = within(pane).getByRole("button", { name: "編集する" });
    // 実行（1 回目）
    await userEvent.click(edit);
    // 検証
    expect(edit).toHaveAttribute("aria-pressed", "true");
    expect(within(pane).getByRole("textbox", { name: "ローカルルールの本文" })).toBeInTheDocument();
    expect(within(pane).queryByRole("group", { name: "詳細の表示" })).toBeNull();
    expect(within(pane).queryByRole("textbox", { name: "CLAUDE.local.md へのコメント" })).toBeNull();
    // 実行（2 回目）
    await userEvent.click(edit);
    // 検証
    expect(within(pane).queryByRole("textbox", { name: "ローカルルールの本文" })).toBeNull();
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
  });

  // 本文の入力の途中で「コメント」のタブを選んでも、入力を残す（正常系）
  test("workspace_rule_panel_when_comments_while_editing", async () => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    await renderInPreviewRouter({ path: "/?rule=local", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "ルール" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    await userEvent.click(within(pane).getByRole("button", { name: "編集する" }));
    await userEvent.type(within(pane).getByRole("textbox", { name: "ローカルルールの本文" }), "|");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "トップバーから開く" }));
    // 検証
    const tabs = within(pane).getByRole("group", { name: "詳細の表示" });
    expect(within(tabs).getByRole("button", { name: "コメント" })).toHaveAttribute("aria-pressed", "true");
    expect(within(pane).getByRole("textbox", { name: "CLAUDE.local.md へのコメント" })).toBeInTheDocument();
    // 実行
    await userEvent.click(within(tabs).getByRole("button", { name: "本文" }));
    // 検証
    expect(within(pane).getByRole("textbox", { name: "ローカルルールの本文" })).toHaveValue(`${R1}|`);
  });

  // 全画面でも入力を残し、閉じたら全画面表示のボタンへ戻る（正常系）
  test("workspace_rule_panel_when_full", async () => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    await renderInPreviewRouter({ path: "/?rule=local", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "ルール" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    await userEvent.click(within(pane).getByRole("button", { name: "編集する" }));
    await userEvent.type(within(pane).getByRole("textbox", { name: "ローカルルールの本文" }), "|");
    // 実行（全画面を開く）
    await userEvent.click(within(pane).getByRole("button", { name: "全画面表示" }));
    // 検証
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("textbox", { name: "ローカルルールの本文" })).toHaveValue(`${R1}|`);
    expect(within(dialog).queryByRole("button", { name: "ルールを閉じる" })).toBeNull();
    // 実行（元の大きさに戻す）
    await userEvent.click(within(dialog).getByRole("button", { name: "元の大きさに戻す" }));
    // 検証
    await waitFor(() => { expect(screen.queryByRole("dialog")).toBeNull(); });
    expect(within(pane).getByRole("textbox", { name: "ローカルルールの本文" })).toHaveValue(`${R1}|`);
    await waitFor(() => { expect(within(pane).getByRole("button", { name: "全画面表示" })).toHaveFocus(); });
  });

  // 戻る・進むで項目と行き来する（正常系）
  test("workspace_rule_panel_when_history", async () => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    const onApi = vi.fn<(api: ReturnType<typeof usePreviewSearch>) => void>();
    const Host = () => {
      const api = usePreviewSearch();
      useEffect(() => { onApi(api); });
      return api.search.rule === "local" ? <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> : null;
    };
    const { router } = await renderInPreviewRouter({ path: "/?tab=decisions", ui: <Host /> });
    act(() => { onApi.mock.lastCall?.[0].openItem({ id: "D-1" }); });
    await waitFor(() => { expect(onApi.mock.lastCall?.[0].search.id).toBe("D-1"); });
    // 実行（開く）
    act(() => { onApi.mock.lastCall?.[0].setRule({ rule: "local" }); });
    // 検証
    const pane = await screen.findByRole("complementary", { name: "ルール" });
    expect(within(pane).getByRole("button", { name: "前の項目へ戻る" })).not.toHaveAttribute("aria-disabled");
    expect(within(pane).getByRole("button", { name: "次の項目へ進む" })).toHaveAttribute("aria-disabled", "true");
    // 実行（戻る）
    await userEvent.click(within(pane).getByRole("button", { name: "前の項目へ戻る" }));
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ id: "D-1" }); });
    expect(router.state.location.search).not.toHaveProperty("rule");
  });

  // 本文のスクロール領域にルールごとの識別子を付ける（正常系）
  test.each([
    { rule: "local" as const, full: false, expected: "rule:local" },
    { rule: "local" as const, full: true, expected: "rule:local" },
    { rule: "workspace" as const, full: false, expected: "rule:workspace" },
    { rule: "workspace" as const, full: true, expected: "rule:workspace" },
  ])("workspace_rule_panel_when_scroll_id ($rule, full: $full)", async ({ rule, full, expected }) => {
    // 準備
    stubRule({ rule, content: R1 });
    await renderInPreviewRouter({ path: `/?rule=${rule}`, ui: <WorkspaceRulePanel rule={rule} onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "ルール" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    // 実行
    if (full) await userEvent.click(within(pane).getByRole("button", { name: "全画面表示" }));
    const shown = full ? await screen.findByRole("dialog") : pane;
    // 検証
    expect(shown.querySelector("[data-selection-scope]")).toHaveAttribute("data-scroll-restoration-id", expected);
  });
});

describe("WorkspaceRulePanel header and scope", () => {
  // 右端のボタンのツールチップ（正常系）
  test("workspace_rule_panel_when_close_title", async () => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> });
    // 検証（ペイン）
    expect(await screen.findByRole("button", { name: "ルールを閉じる" })).toHaveAttribute("data-tooltip", "閉じる");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "全画面表示" }));
    // 検証（全画面）
    expect(await screen.findByRole("button", { name: "元の大きさに戻す" })).toHaveAttribute("data-tooltip", "元の大きさに戻す（Esc）");
    expect(screen.getByRole("button", { name: "元の大きさに戻す" })).toHaveAttribute("aria-keyshortcuts", "Escape");
  });

  // 入口を閉じた後にフォーカスを受ける領域を示す（正常系）
  test("workspace_rule_panel_selection_scope", async () => {
    // 準備
    stubRule({ rule: "local", content: R1 });
    const { container } = await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} /> });
    await waitFor(() => { expect(screen.getByRole("complementary", { name: "ルール" })).toHaveTextContent("案は 3 つまで"); });
    const scope = container.querySelector<HTMLElement>("[data-selection-scope]");
    // 実行
    scope?.focus();
    // 検証
    expect(scope).toHaveTextContent("案は 3 つまで");
    expect(scope).toHaveFocus();
  });
});

describe("WorkspaceRulePanel stacking", () => {
  afterEach(() => { usePanelFrontStore.setState({ front: "left" }); });

  const paneOf = (): HTMLElement => screen.getByRole("complementary", { name: "ルール" });

  // 前に出している間のみ、重なり順の属性を持つ（正常系）
  test.each([
    { name: "not_raised", raised: false, operate: () => undefined, layer: undefined },
    { name: "raised", raised: true, operate: () => undefined, layer: "front" },
    { name: "left_operated", raised: true, operate: () => { usePanelFrontStore.getState().bringToFront("left"); }, layer: "back" },
    {
      name: "pressed",
      raised: true,
      operate: () => {
        usePanelFrontStore.getState().bringToFront("left");
        fireEvent.pointerDown(screen.getByRole("heading", { name: "CLAUDE.local.md" }));
      },
      layer: "front",
    },
    {
      name: "focused",
      raised: true,
      operate: () => {
        usePanelFrontStore.getState().bringToFront("left");
        screen.getByRole("button", { name: "ルールを閉じる" }).focus();
      },
      layer: "front",
    },
  ])("workspace_rule_panel_when_raised ($name)", async ({ raised, operate, layer }) => {
    // 準備
    await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} raised={raised} /> });
    await screen.findByRole("complementary", { name: "ルール" });
    // 実行
    act(operate);
    // 検証
    expect(paneOf().hasAttribute("data-raised")).toBe(raised);
    expect(paneOf().dataset["layer"]).toBe(layer);
  });

  /** 外のボタンで `raised` を切り替える */
  const RaisedHost = () => {
    const [raised, setRaised] = useState(false);
    return (
      <>
        <button type="button" onClick={() => { setRaised(!raised); }}>切り替える</button>
        <WorkspaceRulePanel rule="local" onClose={vi.fn()} raised={raised} />
      </>
    );
  };

  // 開いたままコメントの一覧から開くと、見出しへフォーカスを移して前に出す（正常系）
  test("workspace_rule_panel_when_raised_later", async () => {
    // 準備
    await renderInPreviewRouter({ path: "/", ui: <RaisedHost /> });
    await screen.findByRole("complementary", { name: "ルール" });
    const button = screen.getByRole("button", { name: "切り替える" });
    act(() => {
      button.focus();
      usePanelFrontStore.getState().bringToFront("left");
    });
    // 実行（前に出す）
    fireEvent.click(button);
    // 検証
    await waitFor(() => { expect(screen.getByRole("heading", { name: "CLAUDE.local.md" })).toHaveFocus(); });
    expect(paneOf().dataset["layer"]).toBe("front");
    // 実行（元に戻す）
    act(() => { button.focus(); });
    fireEvent.click(button);
    // 検証
    await waitFor(() => { expect(paneOf()).not.toHaveAttribute("data-raised"); });
    expect(button).toHaveFocus();
  });

  // 後ろの画面の間は操作できない（正常系）
  test.each([true, false])("workspace_rule_panel_when_inert (%s)", async (inert) => {
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <WorkspaceRulePanel rule="local" onClose={vi.fn()} inert={inert} /> });
    // 検証
    expect((await screen.findByRole("complementary", { name: "ルール" })).hasAttribute("inert")).toBe(inert);
  });
});
