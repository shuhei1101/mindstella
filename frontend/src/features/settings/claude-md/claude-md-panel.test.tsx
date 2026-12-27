import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useEffect, useState, type ComponentProps } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ClaudeMdPanel as Panel } from "@/features/settings/claude-md/claude-md-panel";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { claudeMdFileOf, claudeMdHandlers } from "@/testing/msw/claude-md";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter } from "@/testing/render";

// 本文は mdmark の配布物で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

type PanelProps = ComponentProps<typeof Panel>;

/** 選んだタブと全画面を持つ、使用する側の代わり */
const ClaudeMdPanel = (props: Omit<PanelProps, "view" | "onView">) => {
  const [view, setView] = useState<PanelProps["view"]>({ tab: "main", full: false });
  return (
    <>
      <button type="button" onClick={() => { setView((current) => ({ ...current, tab: "comments" })); }}>トップバーから開く</button>
      <Panel {...props} view={view} onView={setView} />
    </>
  );
};

const ANCESTOR = "3f9a1c0b7e42";
const LOCAL = claudeMdFileOf({ id: "local", scope: "workspace", path: "/w/ws/CLAUDE.local.md" });
const WORKSPACE = claudeMdFileOf({ id: "workspace", scope: "workspace", path: "/w/ws/CLAUDE.md" });
const ANCESTOR_FILE = claudeMdFileOf({ id: ANCESTOR, scope: "ancestor", path: "/w/CLAUDE.md" });

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";

/** 一覧と、どのファイルでも R1 の本文を返却する */
const stubFiles = (files: readonly ClaudeMdFile[] = [ANCESTOR_FILE, WORKSPACE, LOCAL]): void => {
  server.use(...claudeMdHandlers({ files, contents: { local: R1, workspace: R1, [ANCESTOR]: R1 } }));
};

const problem = () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "参照できません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } });

describe("ClaudeMdPanel", () => {
  // CLAUDE.md の本文を描き、見出しへフォーカスを移す（正常系）
  test.each([
    { name: "local", id: "local", writable: true, file: "CLAUDE.local.md" },
    { name: "workspace", id: "workspace", writable: true, file: "CLAUDE.md" },
    { name: "ancestor", id: ANCESTOR, writable: true, file: "CLAUDE.md" },
    { name: "ancestor_not_writable", id: ANCESTOR, writable: false, file: "CLAUDE.md" },
  ])("claude_md_panel ($name)", async ({ id, writable, file }) => {
    // 準備
    stubFiles([{ ...ANCESTOR_FILE, writable }, WORKSPACE, LOCAL]);
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id={id} onClose={vi.fn()} /> });
    // 検証
    await waitFor(() => { expect(screen.getByRole("complementary", { name: "CLAUDE.md のペイン" })).toHaveTextContent("案は 3 つまで"); });
    expect(screen.getByRole("heading", { name: file })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "編集する" }) !== null).toBe(writable);
  });

  /** 使用する側と同じく、URL の `rule` を `key` と一緒に指定する */
  const SwitchedPanel = ({ onApi }: { onApi: (api: ReturnType<typeof usePreviewSearch>) => void }) => {
    const api = usePreviewSearch();
    useEffect(() => { onApi(api); });
    const { rule } = api.search;
    return rule === undefined ? null : <ClaudeMdPanel key={rule} id={rule} onClose={vi.fn()} />;
  };

  // 別のファイルを開くときは、適用していない入力の破棄を確認する（正常系）
  test.each([
    { name: "canceled", press: "キャンセル", rule: "local" },
    { name: "discarded", press: "入力を破棄", rule: "workspace" },
  ])("claude_md_panel_when_other_rule ($name)", async ({ press, rule }) => {
    // 準備
    stubFiles();
    server.use(http.get("*/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    const onApi = vi.fn<(api: ReturnType<typeof usePreviewSearch>) => void>();
    const { router } = await renderInPreviewRouter({ path: "/?rule=local", ui: <SwitchedPanel onApi={onApi} /> });
    await userEvent.type(await screen.findByRole("textbox", { name: "CLAUDE.local.md へのコメント" }), "書きかけ");
    await userEvent.click(await screen.findByRole("button", { name: "編集する" }));
    await userEvent.type(await screen.findByRole("textbox", { name: "CLAUDE.local.md の本文" }), "|");
    // 実行
    act(() => { onApi.mock.lastCall?.[0].setRule({ rule: "workspace" }); });
    await userEvent.click(within(await screen.findByRole("dialog", { name: "適用していない入力を破棄しますか" })).getByRole("button", { name: press }));
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ rule }); });
    if (rule === "local") {
      expect(screen.getByRole("textbox", { name: "CLAUDE.local.md の本文" })).toHaveValue(`${R1}|`);
      return;
    }
    await waitFor(() => { expect(screen.getByRole("heading", { name: "CLAUDE.md" })).toHaveFocus(); });
    expect(screen.queryByRole("textbox", { name: "CLAUDE.local.md の本文" })).toBeNull();
    expect(screen.getByRole("textbox", { name: "CLAUDE.md へのコメント" })).toHaveValue("");
  });

  // 書きかけのコメントを別のファイルの入力欄に引き継がず、元のファイルを開き直すと下書きから表示する（正常系）
  test("claude_md_panel_when_rule_switched_with_draft", async () => {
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

  // ファイルのパスをコピーする（正常系）
  test.each([
    { name: "link", id: ANCESTOR, file: { ...ANCESTOR_FILE, real_path: "/repo/rules.md" }, copied: "/repo/rules.md" },
    { name: "file", id: ANCESTOR, file: ANCESTOR_FILE, copied: "/w/CLAUDE.md" },
    { name: "missing", id: "workspace", file: { ...WORKSPACE, status: "missing" as const, writable: false }, copied: null },
  ])("claude_md_panel_when_copy_path ($name)", async ({ id, file, copied }) => {
    // 準備
    stubFiles([file]);
    const user = userEvent.setup();
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id={id} onClose={vi.fn()} /> });
    // 検証
    if (copied === null) {
      expect(await screen.findByText(/^まだ配置されていません。/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "パスをコピー" })).toBeNull();
      return;
    }
    await user.click(await screen.findByRole("button", { name: "パスをコピー" }));
    await waitFor(async () => { expect(await navigator.clipboard.readText()).toBe(copied); });
  });

  // 本文を表示できない理由を出す（正常系）
  test.each<{ name: string; reason: ClaudeMdFile["reason"]; id: string; text: string | RegExp; comments: boolean }>([
    { name: "not_found", reason: null, id: "0123456789ab", text: /^このファイルは見つかりません。/, comments: false },
    { name: "broken_link", reason: "broken_link", id: ANCESTOR, text: "リンク先のファイルがありません。", comments: true },
    { name: "permission", reason: "permission", id: ANCESTOR, text: "ファイルを参照する権限がありません。", comments: true },
    { name: "not_utf8", reason: "not_utf8", id: ANCESTOR, text: "文字コードが UTF-8 ではないため、読み込めません。", comments: true },
    { name: "not_file", reason: "not_file", id: ANCESTOR, text: "通常のファイルではないため、読み込めません。", comments: true },
  ])("claude_md_panel_when_notice ($name)", async ({ reason, id, text, comments }) => {
    // 準備
    stubFiles([{ ...ANCESTOR_FILE, status: "unreadable", reason, writable: false }]);
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id={id} onClose={vi.fn()} /> });
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(screen.queryByRole("button", { name: "編集する" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "CLAUDE.md へのコメント" }) !== null).toBe(comments);
  });

  // 無いファイルの案内を出す（正常系）
  test.each([
    { name: "local", file: { ...LOCAL, status: "missing" as const }, text: /^CLAUDE\.local\.md はまだありません。見出しの「編集する」から記載できます。$/, editable: true },
    { name: "local_not_writable", file: { ...LOCAL, status: "missing" as const, writable: false }, text: /^CLAUDE\.local\.md はまだありません。$/, editable: false },
    { name: "workspace", file: { ...WORKSPACE, status: "missing" as const, writable: false }, text: /^まだ配置されていません。/, editable: false },
  ])("claude_md_panel_when_missing ($name)", async ({ file, text, editable }) => {
    // 準備
    stubFiles([file]);
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id={file.id} onClose={vi.fn()} /> });
    // 検証
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "編集する" }) !== null).toBe(editable);
  });

  // 読み込めなければ知らせを出す（異常系）
  test.each([
    { name: "list", path: "*/api/claude-md" },
    { name: "body", path: "*/api/claude-md/local" },
  ])("claude_md_panel_when_failed ($name)", async ({ path }) => {
    // 準備
    stubFiles();
    server.use(http.get(path, problem));
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} /> });
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent("CLAUDE.md を読み込めませんでした。ペインを閉じて、もう一度開いてください。");
    expect(screen.queryByRole("textbox", { name: "CLAUDE.local.md の本文" })).toBeNull();
  });

  // 閉じるボタンで onClose を呼ぶ（正常系）
  test("claude_md_panel_when_close", async () => {
    // 準備
    const onClose = vi.fn();
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id="local" onClose={onClose} /> });
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "CLAUDE.local.md を閉じる" }));
    // 検証
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // 本文とコメントのタブを切り替え、コメントは表示しているファイルへのものだけを出す（正常系）
  test("claude_md_panel_when_tabs", async () => {
    // 準備
    stubFiles();
    server.use(
      http.get("*/api/comments", () =>
        HttpResponse.json({
          items: [
            { id: "C-1", thread: null, target: "local-rule", target_title: "CLAUDE.local.md", loc: null, body: "表の列を見直したい", created: "2026-11-01T00:01:00+00:00" },
            { id: "C-3", thread: null, target: "claude-md:/w/CLAUDE.md", target_title: "CLAUDE.md", loc: null, body: "全体の決まりを変えたい", created: "2026-11-01T00:03:00+00:00" },
            { id: "C-2", thread: null, target: "D-1", target_title: "D-1の題", loc: null, body: "案 A にする", created: "2026-11-01T00:02:00+00:00" },
          ],
          drafts: [],
        }),
      ),
    );
    await renderInPreviewRouter({ path: "/?rule=local", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "CLAUDE.md のペイン" });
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
  test("claude_md_panel_when_edit", async () => {
    // 準備
    stubFiles();
    await renderInPreviewRouter({ path: "/?rule=local", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "CLAUDE.md のペイン" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    await userEvent.click(within(pane).getByRole("button", { name: "コメント" }));
    const edit = within(pane).getByRole("button", { name: "編集する" });
    // 実行（1 回目）
    await userEvent.click(edit);
    // 検証
    expect(edit).toHaveAttribute("aria-pressed", "true");
    expect(within(pane).getByRole("textbox", { name: "CLAUDE.local.md の本文" })).toBeInTheDocument();
    expect(within(pane).queryByRole("group", { name: "詳細の表示" })).toBeNull();
    expect(within(pane).queryByRole("textbox", { name: "CLAUDE.local.md へのコメント" })).toBeNull();
    // 実行（2 回目）
    await userEvent.click(edit);
    // 検証
    expect(within(pane).queryByRole("textbox", { name: "CLAUDE.local.md の本文" })).toBeNull();
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
  });

  // 本文の入力の途中で「コメント」のタブを選んでも、入力を残す（正常系）
  test("claude_md_panel_when_comments_while_editing", async () => {
    // 準備
    stubFiles();
    await renderInPreviewRouter({ path: "/?rule=local", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "CLAUDE.md のペイン" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    await userEvent.click(within(pane).getByRole("button", { name: "編集する" }));
    await userEvent.type(within(pane).getByRole("textbox", { name: "CLAUDE.local.md の本文" }), "|");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "トップバーから開く" }));
    // 検証
    const tabs = within(pane).getByRole("group", { name: "詳細の表示" });
    expect(within(tabs).getByRole("button", { name: "コメント" })).toHaveAttribute("aria-pressed", "true");
    expect(within(pane).getByRole("textbox", { name: "CLAUDE.local.md へのコメント" })).toBeInTheDocument();
    // 実行
    await userEvent.click(within(tabs).getByRole("button", { name: "本文" }));
    // 検証
    expect(within(pane).getByRole("textbox", { name: "CLAUDE.local.md の本文" })).toHaveValue(`${R1}|`);
  });

  // 全画面でも入力を残し、閉じたら全画面表示のボタンへ戻る（正常系）
  test("claude_md_panel_when_full", async () => {
    // 準備
    stubFiles();
    await renderInPreviewRouter({ path: "/?rule=local", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "CLAUDE.md のペイン" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    await userEvent.click(within(pane).getByRole("button", { name: "編集する" }));
    await userEvent.type(within(pane).getByRole("textbox", { name: "CLAUDE.local.md の本文" }), "|");
    // 実行（全画面を開く）
    await userEvent.click(within(pane).getByRole("button", { name: "全画面表示" }));
    // 検証
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("textbox", { name: "CLAUDE.local.md の本文" })).toHaveValue(`${R1}|`);
    expect(within(dialog).queryByRole("button", { name: "CLAUDE.local.md を閉じる" })).toBeNull();
    // 実行（元の大きさに戻す）
    await userEvent.click(within(dialog).getByRole("button", { name: "元の大きさに戻す" }));
    // 検証
    await waitFor(() => { expect(screen.queryByRole("dialog")).toBeNull(); });
    expect(within(pane).getByRole("textbox", { name: "CLAUDE.local.md の本文" })).toHaveValue(`${R1}|`);
    await waitFor(() => { expect(within(pane).getByRole("button", { name: "全画面表示" })).toHaveFocus(); });
  });

  // 戻る・進むで項目と行き来する（正常系）
  test("claude_md_panel_when_history", async () => {
    // 準備
    stubFiles();
    const onApi = vi.fn<(api: ReturnType<typeof usePreviewSearch>) => void>();
    const Host = () => {
      const api = usePreviewSearch();
      useEffect(() => { onApi(api); });
      return api.search.rule === ANCESTOR ? <ClaudeMdPanel id={ANCESTOR} onClose={vi.fn()} /> : null;
    };
    const { router } = await renderInPreviewRouter({ path: "/?tab=decisions", ui: <Host /> });
    act(() => { onApi.mock.lastCall?.[0].openItem({ id: "D-1" }); });
    await waitFor(() => { expect(onApi.mock.lastCall?.[0].search.id).toBe("D-1"); });
    // 実行（開く）
    act(() => { onApi.mock.lastCall?.[0].setRule({ rule: ANCESTOR }); });
    // 検証
    const pane = await screen.findByRole("complementary", { name: "CLAUDE.md のペイン" });
    expect(within(pane).getByRole("button", { name: "前の項目へ戻る" })).not.toHaveAttribute("aria-disabled");
    expect(within(pane).getByRole("button", { name: "次の項目へ進む" })).toHaveAttribute("aria-disabled", "true");
    // 実行（戻る）
    await userEvent.click(within(pane).getByRole("button", { name: "前の項目へ戻る" }));
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ id: "D-1" }); });
    expect(router.state.location.search).not.toHaveProperty("rule");
  });

  // 本文のスクロール領域にファイルごとの識別子を付ける（正常系）
  test.each([
    { id: "local", full: false },
    { id: "local", full: true },
    { id: "workspace", full: false },
    { id: "workspace", full: true },
    { id: ANCESTOR, full: false },
    { id: ANCESTOR, full: true },
  ])("claude_md_panel_when_scroll_id ($id, full: $full)", async ({ id, full }) => {
    // 準備
    stubFiles();
    await renderInPreviewRouter({ path: `/?rule=${id}`, ui: <ClaudeMdPanel id={id} onClose={vi.fn()} /> });
    const pane = screen.getByRole("complementary", { name: "CLAUDE.md のペイン" });
    await waitFor(() => { expect(pane).toHaveTextContent("案は 3 つまで"); });
    // 実行
    if (full) await userEvent.click(within(pane).getByRole("button", { name: "全画面表示" }));
    const shown = full ? await screen.findByRole("dialog") : pane;
    // 検証
    expect(shown.querySelector("[data-selection-scope]")).toHaveAttribute("data-scroll-restoration-id", `rule:${id}`);
  });
});

describe("ClaudeMdPanel header and scope", () => {
  // 右端のボタンのツールチップ（正常系）
  test("claude_md_panel_when_close_title", async () => {
    // 準備
    stubFiles();
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} /> });
    // 検証（ペイン）
    expect(await screen.findByRole("button", { name: "CLAUDE.local.md を閉じる" })).toHaveAttribute("data-tooltip", "閉じる");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "全画面表示" }));
    // 検証（全画面）
    expect(await screen.findByRole("button", { name: "元の大きさに戻す" })).toHaveAttribute("data-tooltip", "元の大きさに戻す（Esc）");
    expect(screen.getByRole("button", { name: "元の大きさに戻す" })).toHaveAttribute("aria-keyshortcuts", "Escape");
  });

  // 入口を閉じた後にフォーカスを受ける領域を示し、Tab でも移れる（正常系）
  test.each([
    { name: "panel", full: false },
    { name: "full", full: true },
  ])("claude_md_panel_selection_scope ($name)", async ({ full }) => {
    // 準備
    stubFiles();
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} /> });
    if (full) await userEvent.click(await screen.findByRole("button", { name: "全画面表示" }));
    const frame = await screen.findByRole(full ? "dialog" : "complementary");
    const scope = await within(frame).findByRole("region", { name: "CLAUDE.md のペインの本文" });
    // 実行
    scope.focus();
    // 検証
    await waitFor(() => { expect(scope).toHaveTextContent("案は 3 つまで"); });
    expect(scope).toHaveAttribute("data-selection-scope");
    expect(scope).toHaveAttribute("tabindex", "0");
    expect(scope).toHaveFocus();
  });
});

describe("ClaudeMdPanel stacking", () => {
  afterEach(() => { usePanelFrontStore.setState({ front: "left" }); });

  const paneOf = (): HTMLElement => screen.getByRole("complementary", { name: "CLAUDE.md のペイン" });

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
        screen.getByRole("button", { name: "CLAUDE.local.md を閉じる" }).focus();
      },
      layer: "front",
    },
  ])("claude_md_panel_when_raised ($name)", async ({ raised, operate, layer }) => {
    // 準備
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} raised={raised} /> });
    await screen.findByRole("complementary", { name: "CLAUDE.md のペイン" });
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
        <ClaudeMdPanel id="local" onClose={vi.fn()} raised={raised} />
      </>
    );
  };

  // 開いたままコメントの一覧から開くと、見出しへフォーカスを移して前に出す（正常系）
  test("claude_md_panel_when_raised_later", async () => {
    // 準備
    await renderInPreviewRouter({ path: "/", ui: <RaisedHost /> });
    await screen.findByRole("complementary", { name: "CLAUDE.md のペイン" });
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
  test.each([true, false])("claude_md_panel_when_inert (%s)", async (inert) => {
    // 実行
    await renderInPreviewRouter({ path: "/", ui: <ClaudeMdPanel id="local" onClose={vi.fn()} inert={inert} /> });
    // 検証
    expect((await screen.findByRole("complementary", { name: "CLAUDE.md のペイン" })).hasAttribute("inert")).toBe(inert);
  });
});
