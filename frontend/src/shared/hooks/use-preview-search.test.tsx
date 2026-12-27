import { act, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";

import type { PreviewSearch, PreviewTab } from "@/shared/core/preview-search";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRightEntryStore } from "@/shared/stores/right-entry-store";
import { writeListPages } from "@/shared/stores/screen-state-store";
import { renderPreviewHook } from "@/testing/render";

type Api = ReturnType<typeof usePreviewSearch>;

/** 操作と、その操作が画面に反映されたかの判定 */
type Step = { act: (api: Api) => void; done: (search: PreviewSearch) => boolean };

const open = (id: string): Step => ({ act: (api) => { api.openItem({ id }); }, done: (search) => search.id === id });
const pick = (tab: PreviewTab): Step => ({ act: (api) => { api.setTab(tab); }, done: (search) => search.tab === tab });
const back = (id: string): Step => ({ act: (api) => { api.backItem(); }, done: (search) => search.id === id });
const forward = (id: string): Step => ({ act: (api) => { api.forwardItem(); }, done: (search) => search.id === id });

afterEach(() => {
  sessionStorage.clear();
});

describe("usePreviewSearch", () => {
  // 項目の移動は追加する（正常系）
  test("use_preview_search_when_open_item", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.openItem({ id: "D-1" }); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
    expect(history.length).toBe(before + 1);
  });

  // 絞り込みは置き換える（正常系）
  test("use_preview_search_when_set_filters", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.setFilters({ filters: { status: "保留" } }); });
    // 検証
    await waitFor(() => { expect(result.current.search.f).toEqual({ status: "保留" }); });
    expect(history.length).toBe(before);
  });

  // 画面の移動（正常系）
  test("use_preview_search_when_change_tab", async () => {
    // 準備
    const { result } = await renderPreviewHook({ path: "/?tab=decisions&view=table&id=D-1&diff=V-1&sort=id&f.status=%E4%BF%9D%E7%95%99", useHook: usePreviewSearch });
    // 実行
    act(() => { result.current.setTab("tasks"); });
    // 検証
    await waitFor(() => { expect(result.current.search.tab).toBe("tasks"); });
    expect(result.current.search).toMatchObject({ id: "D-1", diff: "V-1", f: {} });
    expect(result.current.search.view).toBeUndefined();
    expect(result.current.search.sort).toBeUndefined();
  });

  // 画面の移動でタグの条件を解除する（正常系）
  test("use_preview_search_when_change_tab_with_tag_condition", async () => {
    // 準備
    const { result } = await renderPreviewHook({ path: `/?tab=decisions&tagmatch=any&tx=${encodeURIComponent('{"field":"tags","op":"ne","values":["廃止"]}')}`, useHook: usePreviewSearch });
    // 実行
    act(() => { result.current.setTab("tasks"); });
    // 検証
    await waitFor(() => { expect(result.current.search.tab).toBe("tasks"); });
    expect(result.current.search.tagmatch).toBeUndefined();
    expect(result.current.search.tx).toBeUndefined();
  });

  // タグの条件をまとめて置き換える（正常系）
  test("use_preview_search_when_set_tag_condition", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks&f.tags=%E7%94%BB%E9%9D%A2", useHook: usePreviewSearch });
    const before = router.history.length;
    const tx = '{"field":"tags","op":"ne","values":["廃止"]}';
    // 実行
    act(() => { result.current.setTagCondition({ f: { status: "未着手" }, tagmatch: undefined, tx }); });
    // 検証
    await waitFor(() => { expect(result.current.search.tx).toBe(tx); });
    expect(result.current.search.f).toEqual({ status: "未着手" });
    expect(router.history.length).toBe(before);
  });
  // コメントの一覧の中の移動は置き換える（正常系）
  test("use_preview_search_when_set_comments", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?panel=comments", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.setComments({ thread: "TH-1" }); });
    // 検証
    await waitFor(() => { expect(result.current.search.thread).toBe("TH-1"); });
    expect(history.length).toBe(before);
  });

  // コメントの一覧を閉じる（正常系）
  test("use_preview_search_when_close_comments", async () => {
    // 準備
    const { result } = await renderPreviewHook({ path: "/?panel=comments&thread=TH-1&review=1&tstatus=all&ttag=%E7%94%BB%E9%9D%A2", useHook: usePreviewSearch });
    // 実行
    act(() => { result.current.setPanel(undefined); });
    // 検証
    await waitFor(() => { expect(result.current.search.panel).toBeUndefined(); });
    expect(result.current.search).not.toHaveProperty("thread");
    expect(result.current.search.review).toBeUndefined();
    expect(result.current.search.tstatus).toBeUndefined();
    expect(result.current.search.ttag).toBeUndefined();
  });

  // 並べ替えは追加し、初期設定に戻すときは置き換える（正常系）
  test("use_preview_search_when_set_sort", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions&view=table", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.setSort({ sort: "title" }); });
    // 検証
    await waitFor(() => { expect(result.current.search.sort).toBe("title"); });
    expect(history.length).toBe(before + 1);
    // 実行
    act(() => { result.current.setSort({ sort: undefined, replace: true }); });
    // 検証
    await waitFor(() => { expect(result.current.search.sort).toBeUndefined(); });
    expect(history.length).toBe(before + 1);
  });

  // ドロワーのタグの条件は 1 つ追加する（正常系）
  test("use_preview_search_when_push_tag_condition", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=tasks", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.pushTagCondition({ f: { tags: "画面|保存" }, tagmatch: "any", tx: undefined }); });
    await waitFor(() => { expect(result.current.search.tagmatch).toBe("any"); });
    act(() => { result.current.pushTagMatch(undefined); });
    // 検証
    await waitFor(() => { expect(result.current.search.tagmatch).toBeUndefined(); });
    expect(result.current.search.f).toEqual({ tags: "画面|保存" });
    expect(history.length).toBe(before + 2);
  });

  // 一覧から開いたマーカーを持つ（正常系）
  test("use_preview_search_when_open_item_from_list", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    // 実行
    act(() => { result.current.openItem({ id: "D-2", fromList: true }); });
    await waitFor(() => { expect(result.current.search.id).toBe("D-2"); });
    // 検証
    expect(result.current.fromList).toBe(true);
    // 実行
    act(() => { result.current.openItem({ id: "D-1" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
    // 検証
    expect(result.current.fromList).toBe(false);
    expect((history.location.state as { trail?: { items: string[] } }).trail?.items).toEqual(["D-2", "D-1"]);
  });

  // 詳細の戻るは並べ替えの履歴を飛ばす（正常系）
  test("use_preview_search_when_back_item_skips_sort", async () => {
    // 準備
    const { result } = await renderPreviewHook({ path: "/?tab=decisions&view=table", useHook: usePreviewSearch });
    act(() => { result.current.openItem({ id: "D-2" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("D-2"); });
    act(() => { result.current.setSort({ sort: "-updated" }); });
    await waitFor(() => { expect(result.current.search.sort).toBe("-updated"); });
    act(() => { result.current.openItem({ id: "D-4" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("D-4"); });
    // 実行
    act(() => { result.current.backItem(); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("D-2"); });
    expect(result.current.search.sort).toBe("-updated");
    expect(result.current.canBack).toBe(false);
  });

  // タブの切り替えは置き換える（正常系）
  test("use_preview_search_when_set_tab_replaces", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    act(() => { result.current.openItem({ id: "D-1" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
    const before = history.length;
    // 実行
    act(() => { result.current.setTab("tasks"); });
    // 検証
    await waitFor(() => { expect(result.current.search.tab).toBe("tasks"); });
    expect(history.length).toBe(before);
  });

  // 一覧で場所を表示する（正常系）
  test.each([
    { name: "other_tab", url: "/?tab=decisions&view=table&f.status=%E4%BF%9D%E7%95%99&id=A-3", expected: { tab: "docs", id: "A-3", view: undefined, f: {} } },
    { name: "same_tab", url: "/?tab=docs&view=board&id=A-3", expected: { tab: "docs", id: "A-3", view: "board", f: {} } },
  ])("use_preview_search_when_locate_item", async ({ url, expected }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: url, useHook: usePreviewSearch });
    const before = history.length;
    const fromList = result.current.fromList;
    // 実行
    act(() => { result.current.locateItem("docs"); });
    // 検証
    await waitFor(() => { expect(result.current.search.tab).toBe("docs"); });
    await waitFor(() => { expect(result.current.fromList).toBe(true); });
    expect(fromList).toBe(false);
    expect({ tab: result.current.search.tab, id: result.current.search.id, view: result.current.search.view, f: result.current.search.f }).toEqual(expected);
    expect(history.length).toBe(before);
  });

  // ルールのペインを開閉する（正常系）
  test.each(["local", "workspace", "3f9a1c0b7e42"])("use_preview_search_when_set_rule (%s)", async (rule) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions&id=D-1&panel=comments", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.setRule({ rule }); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBe(rule); });
    expect(history.length).toBe(before + 1);
    expect(result.current.search.id).toBeUndefined();
    expect(result.current.search.panel).toBe("comments");
    // 実行（同じルールをもう一度開く）
    act(() => { result.current.setRule({ rule }); });
    await act(() => Promise.resolve());
    // 検証
    expect(history.length).toBe(before + 1);
    // 実行（閉じる）
    act(() => { result.current.setRule({ rule: null }); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBeUndefined(); });
    // 実行（左のパネルも閉じて開く）
    act(() => { result.current.setRule({ rule, closePanel: true }); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBe(rule); });
    expect(result.current.search.panel).toBeUndefined();
  });

  // ルールのペインを詳細の履歴に積み、戻る・進むで項目と行き来する（正常系）
  test("use_preview_search_when_rule_in_trail", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    act(() => { result.current.openItem({ id: "D-1" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
    const before = history.length;
    const at = (): (string | undefined)[] => [result.current.search.rule, result.current.search.id];
    // 実行（開く）
    act(() => { result.current.setRule({ rule: "local" }); });
    await waitFor(() => { expect(at()).toEqual(["local", undefined]); });
    act(() => { result.current.setRule({ rule: "workspace" }); });
    // 検証
    await waitFor(() => { expect(at()).toEqual(["workspace", undefined]); });
    expect(history.length).toBe(before + 2);
    expect([result.current.canBack, result.current.canForward]).toEqual([true, false]);
    // 実行・検証（戻る）
    act(() => { result.current.backItem(); });
    await waitFor(() => { expect(at()).toEqual(["local", undefined]); });
    act(() => { result.current.backItem(); });
    await waitFor(() => { expect(at()).toEqual([undefined, "D-1"]); });
    // 実行・検証（進む）
    act(() => { result.current.forwardItem(); });
    await waitFor(() => { expect(at()).toEqual(["local", undefined]); });
    act(() => { result.current.forwardItem(); });
    await waitFor(() => { expect(at()).toEqual(["workspace", undefined]); });
  });

  // タブを押した行がマーカーを持ち、項目を変えない操作で保ち、項目を開く操作で削除する（正常系）
  test.each<{ name: string; act: (api: Api) => void; done: (search: PreviewSearch) => boolean; expected: boolean }>([
    { name: "none", act: () => undefined, done: () => true, expected: true },
    { name: "setFull", act: (api) => { api.setFull(true); }, done: (search) => search.full === "1", expected: true },
    { name: "pushFilters", act: (api) => { api.pushFilters({ status: "確定" }); }, done: (search) => search.f["status"] === "確定", expected: true },
    { name: "setSort", act: (api) => { api.setSort({ sort: "title" }); }, done: (search) => search.sort === "title", expected: true },
    { name: "locateItem", act: (api) => { api.locateItem("docs"); }, done: (search) => search.tab === "docs", expected: true },
    { name: "replaceSearch", act: (api) => { api.replaceSearch({ ...api.search, view: "table" }); }, done: (search) => search.view === "table", expected: true },
    { name: "openItem", act: (api) => { api.openItem({ id: "A-2" }); }, done: (search) => search.id === "A-2", expected: false },
    { name: "setRule", act: (api) => { api.setRule({ rule: "local" }); }, done: (search) => search.rule === "local", expected: false },
    { name: "openList", act: (api) => { api.openList({ tab: "docs", patch: { id: "A-2" } }); }, done: (search) => search.id === "A-2", expected: false },
    { name: "openFromSearch", act: (api) => { api.openFromSearch({ tab: "docs", id: "A-2" }); }, done: (search) => search.id === "A-2", expected: false },
    { name: "openVoiceInput", act: (api) => { api.openVoiceInput({ item: "A-2", full: false }); }, done: (search) => search.id === "A-2", expected: false },
  ])("use_preview_search_when_tab_picked ($name)", async ({ act: operate, done, expected }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=docs&id=A-1", useHook: usePreviewSearch });
    act(() => { result.current.setTab("external"); });
    await waitFor(() => { expect(result.current.search.tab).toBe("external"); });
    // 実行
    act(() => { operate(result.current); });
    // 検証
    await waitFor(() => { expect(done(result.current.search)).toBe(true); });
    expect(result.current.tabPicked).toBe(expected);
    expect(history.location.search).not.toContain("tabPicked");
  });

  // 録音を始めたルールの入力欄を開く（正常系）
  test.each([
    { path: "/?id=D-1&panel=comments", rule: "local", added: 1 },
    { path: "/?rule=3f9a1c0b7e42&panel=comments", rule: "3f9a1c0b7e42", added: 0 },
    { path: "/?rule=workspace&panel=comments", rule: "local", added: 1 },
  ])("use_preview_search_when_open_voice_rule ($path, $rule)", async ({ path, rule, added }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path, useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.openVoiceInput({ rule }); });
    // 検証
    await waitFor(() => { expect(result.current.search.panel).toBeUndefined(); });
    expect(result.current.search.rule).toBe(rule);
    expect(result.current.search.id).toBeUndefined();
    expect(history.length).toBe(before + added);
  });

  // 一覧を取得できない間は「CLAUDE.md」タブを開く（正常系）
  test.each([
    { path: "/?tab=decisions&id=D-1&panel=comments", added: 1 },
    { path: "/?tab=claude-md&rule=local", added: 1 },
    { path: "/?tab=claude-md&panel=comments", added: 0 },
  ])("use_preview_search_when_open_voice_tab ($path)", async ({ path, added }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path, useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.openVoiceInput({ tab: "claude-md" }); });
    // 検証
    await waitFor(() => {
      const { tab, id, rule, panel } = result.current.search;
      expect({ tab, id, rule, panel }).toEqual({ tab: "claude-md", id: undefined, rule: undefined, panel: undefined });
    });
    expect(history.length).toBe(before + added);
  });

  // 詳細の戻る・進むは、移る前か移った先の行のマーカーを持つ（正常系）
  test.each<{ name: string; steps: Step[]; id: string; expected: boolean }>([
    { name: "before_move", steps: [open("A-1"), open("A-2"), pick("docs"), back("A-1")], id: "A-1", expected: true },
    { name: "after_move", steps: [open("A-1"), pick("external"), open("A-2"), back("A-1")], id: "A-1", expected: true },
    { name: "back_and_forward", steps: [open("A-1"), open("A-2"), pick("docs"), back("A-1"), forward("A-2")], id: "A-2", expected: true },
    { name: "none", steps: [open("A-1"), open("A-2"), back("A-1")], id: "A-1", expected: false },
  ])("use_preview_search_when_back_item_keeps_tab_picked ($name)", async ({ steps, id, expected }) => {
    // 準備
    const { result } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    // 実行
    for (const step of steps) {
      act(() => { step.act(result.current); });
      await waitFor(() => { expect(step.done(result.current.search)).toBe(true); });
    }
    // 検証
    await waitFor(() => { expect(result.current.tabPicked).toBe(expected); });
    expect(result.current.search.id).toBe(id);
  });

  // 右のパネルを、パネルの中と外のどちらから開いたかを記録する（正常系）
  test.each<{ name: string; run: (api: Api) => void; within: boolean }>([
    { name: "open_item", run: (api) => { api.openItem({ id: "D-1" }); }, within: false },
    { name: "from_list", run: (api) => { api.openItem({ id: "D-1", fromList: true }); }, within: false },
    { name: "within", run: (api) => { api.openItem({ id: "D-1", within: true }); }, within: true },
    { name: "sibling", run: (api) => { api.openSibling({ id: "D-1" }); }, within: false },
    { name: "sibling_within", run: (api) => { api.openSibling({ id: "D-1", within: true }); }, within: true },
    { name: "search", run: (api) => { api.openFromSearch({ tab: "decisions", id: "D-1" }); }, within: false },
  ])("use_preview_search_when_entry ($name)", async ({ run, within }) => {
    // 準備
    const { result } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    // 記録した値と区別するため、期待する値の逆を入れておく
    const before = { within: !within };
    useRightEntryStore.setState({ entry: before });
    // 実行
    act(() => { run(result.current); });
    // 検証
    expect(useRightEntryStore.getState().entry).toEqual({ within });
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
  });

  // ページの切り替えは積み、開いている項目とマーカーを残す（正常系）
  test.each<{ name: string; tab: PreviewTab; steps: ((api: Api) => void)[]; added: number; expected: Pick<PreviewSearch, "page" | "pages"> }>([
    { name: "turn", tab: "docs", steps: [(api) => { api.turnPage({ page: 2 }); }], added: 1, expected: { page: 2 } },
    { name: "turn_first", tab: "docs", steps: [(api) => { api.turnPage({ page: 2 }); }, (api) => { api.turnPage({ page: 1 }); }], added: 2, expected: {} },
    { name: "column", tab: "tasks", steps: [(api) => { api.turnPage({ page: 2, status: "完了" }); }], added: 1, expected: { pages: { 完了: 2 } } },
    { name: "show", tab: "docs", steps: [(api) => { api.showPage({ page: 2 }); }], added: 0, expected: { page: 2 } },
  ])("use_preview_search_when_turn_page ($name)", async ({ tab, steps, added, expected }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: `/?tab=${tab}`, useHook: usePreviewSearch });
    act(() => { result.current.openItem({ id: "A-1", fromList: true }); });
    await waitFor(() => { expect(result.current.search.id).toBe("A-1"); });
    const before = history.length;
    // 実行
    for (const [at, step] of steps.entries()) {
      act(() => { step(result.current); });
      await waitFor(() => { expect(history.length).toBe(before + Math.min(at + 1, added)); });
    }
    // 検証
    await waitFor(() => { expect({ page: result.current.search.page, pages: result.current.search.pages }).toEqual(expected); });
    expect(history.length).toBe(before + added);
    expect([result.current.search.id, result.current.fromList, result.current.canBack]).toEqual(["A-1", true, false]);
  });

  // 条件を変えると、同じ移動で 1 ページ目に戻す（正常系）
  test.each<{ name: string; run: (api: Api) => void; done: (search: PreviewSearch) => boolean; added: number; page: number | undefined }>([
    { name: "setFilters", run: (api) => { api.setFilters({ filters: { status: "完成" } }); }, done: (search) => search.f["status"] === "完成", added: 0, page: undefined },
    { name: "pushFilters", run: (api) => { api.pushFilters({ status: "完成" }); }, done: (search) => search.f["status"] === "完成", added: 1, page: undefined },
    { name: "setTagMatch", run: (api) => { api.setTagMatch("any"); }, done: (search) => search.tagmatch === "any", added: 0, page: undefined },
    { name: "pushTagMatch", run: (api) => { api.pushTagMatch("any"); }, done: (search) => search.tagmatch === "any", added: 1, page: undefined },
    { name: "setTagCondition", run: (api) => { api.setTagCondition({ f: { tags: "画面" }, tagmatch: undefined, tx: undefined }); }, done: (search) => search.f["tags"] === "画面", added: 0, page: undefined },
    { name: "pushTagCondition", run: (api) => { api.pushTagCondition({ f: { tags: "画面" }, tagmatch: undefined, tx: undefined }); }, done: (search) => search.f["tags"] === "画面", added: 1, page: undefined },
    { name: "pushTagExpr", run: (api) => { api.pushTagExpr("{}"); }, done: (search) => search.tx === "{}", added: 1, page: undefined },
    { name: "setSort", run: (api) => { api.setSort({ sort: "id" }); }, done: (search) => search.sort === "id", added: 1, page: undefined },
    { name: "setTagCondition_keep", run: (api) => { api.setTagCondition({ f: { tags: "画面" }, tagmatch: undefined, tx: undefined, keepPages: true }); }, done: (search) => search.f["tags"] === "画面", added: 0, page: 2 },
    { name: "setSort_keep", run: (api) => { api.setSort({ sort: "id", replace: true, keepPages: true }); }, done: (search) => search.sort === "id", added: 0, page: 2 },
  ])("use_preview_search_when_conditions_reset_page ($name)", async ({ run, done, added, page }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=docs&page=2", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { run(result.current); });
    // 検証
    await waitFor(() => { expect(done(result.current.search)).toBe(true); });
    expect(result.current.search.page).toBe(page);
    expect(history.length).toBe(before + added);
  });

  // 画面と表示形式を移ると、移る先のページを付ける（正常系）
  test.each<{ name: string; path?: string; run: (api: Api) => void; tab: PreviewTab; expected: Pick<PreviewSearch, "page" | "pages"> }>([
    { name: "setTab_docs", run: (api) => { api.setTab("docs"); }, tab: "docs", expected: { page: 2 } },
    { name: "setTab_tasks", run: (api) => { api.setTab("tasks"); }, tab: "tasks", expected: { pages: { 完了: 3 } } },
    { name: "setTab_settings", run: (api) => { api.setTab("settings"); }, tab: "settings", expected: {} },
    { name: "openFromSearch", run: (api) => { api.openFromSearch({ tab: "docs", id: "A-1" }); }, tab: "docs", expected: { page: 2 } },
    { name: "locateItem", run: (api) => { api.locateItem("docs"); }, tab: "docs", expected: { page: 2 } },
    { name: "openList", run: (api) => { api.openList({ tab: "docs", patch: {} }); }, tab: "docs", expected: {} },
    { name: "setView", path: "/?tab=docs&page=2", run: (api) => { api.setView({ view: "table", pages: { page: 3 } }); }, tab: "docs", expected: { page: 3 } },
  ])("use_preview_search_when_page_restored ($name)", async ({ path = "/?tab=research&page=4", run, tab, expected }) => {
    // 準備
    writeListPages({ tab: "docs", view: "cards", pages: { page: 2 } });
    writeListPages({ tab: "tasks", view: "board", pages: { pages: { 完了: 3 } } });
    const { result } = await renderPreviewHook({ path, useHook: usePreviewSearch });
    // 実行
    act(() => { run(result.current); });
    // 検証
    await waitFor(() => { expect({ tab: result.current.search.tab, page: result.current.search.page, pages: result.current.search.pages }).toEqual({ tab, ...expected }); });
  });

  // 別のページの前後の項目へ、履歴 1 つで移る（正常系）
  test("use_preview_search_when_sibling_on_other_page", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=research&page=2&id=R-51", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.openSibling({ id: "R-50", turn: { page: 1 } }); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("R-50"); });
    expect(result.current.search.page).toBeUndefined();
    expect(result.current.fromList).toBe(true);
    expect(history.length).toBe(before + 1);
  });

  // 詳細の戻るはページの履歴を飛ばして残す（正常系）
  test("use_preview_search_when_back_item_keeps_page", async () => {
    // 準備
    const { result } = await renderPreviewHook({ path: "/?tab=research", useHook: usePreviewSearch });
    act(() => { result.current.openItem({ id: "R-1" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("R-1"); });
    act(() => { result.current.turnPage({ page: 2 }); });
    await waitFor(() => { expect(result.current.search.page).toBe(2); });
    act(() => { result.current.openItem({ id: "R-51" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("R-51"); });
    // 実行
    act(() => { result.current.backItem(); });
    // 検証
    await waitFor(() => { expect([result.current.search.id, result.current.search.page]).toEqual(["R-1", 2]); });
  });

  // tpage を残す操作と除く操作（正常系）
  test.each<{ name: string; run: (api: Api) => void; done: (search: PreviewSearch) => boolean; expected: number | undefined }>([
    { name: "thread", run: (api) => { api.setComments({ thread: "TH-1" }); }, done: (search) => search.thread === "TH-1", expected: 2 },
    { name: "tpage", run: (api) => { api.setComments({ tpage: 3 }); }, done: (search) => search.tpage === 3, expected: 3 },
    { name: "openFromSearch", run: (api) => { api.openFromSearch({ tab: "docs", id: "A-1" }); }, done: (search) => search.id === "A-1", expected: 2 },
    { name: "tstatus", run: (api) => { api.setComments({ tstatus: "all" }); }, done: (search) => search.tstatus === "all", expected: undefined },
    { name: "ttag", run: (api) => { api.setComments({ ttag: "画面" }); }, done: (search) => search.ttag === "画面", expected: undefined },
    { name: "close", run: (api) => { api.setPanel(undefined); }, done: (search) => search.panel === undefined, expected: undefined },
    { name: "display", run: (api) => { api.setPanel("display"); }, done: (search) => search.panel === "display", expected: undefined },
    { name: "setRule", run: (api) => { api.setRule({ rule: "local", closePanel: true }); }, done: (search) => search.rule === "local", expected: undefined },
  ])("use_preview_search_when_thread_page ($name)", async ({ run, done, expected }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=docs&panel=comments&tpage=2", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { run(result.current); });
    // 検証
    await waitFor(() => { expect(done(result.current.search)).toBe(true); });
    expect(result.current.search.tpage).toBe(expected);
    if (expected === 3) expect(history.length).toBe(before);
  });

  // 今の画面と同じ種類の項目を検索から開いても、履歴に追加する（正常系）
  test("use_preview_search_when_open_from_search_same_tab", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=tasks&id=T-1&search=1&q=%E7%94%BB%E9%9D%A2", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.openFromSearch({ tab: "tasks", id: "T-2" }); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("T-2"); });
    expect(history.length).toBe(before + 1);
    expect(result.current.search.tab).toBe("tasks");
    expect(result.current.search.search).toBeUndefined();
    expect(result.current.search.q).toBeUndefined();
    expect(result.current.canBack).toBe(true);
    // 実行（ブラウザの戻る操作）
    act(() => { history.back(); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("T-1"); });
    expect(result.current.search).toMatchObject({ search: "1", q: "画面" });
    expect(result.current.canForward).toBe(true);
  });

  // 別の画面の項目を開いても、詳細の履歴を作り直さない（正常系）
  test.each<{ name: string; run: (api: Api) => void; tab: PreviewTab }>([
    { name: "openFromSearch", run: (api) => { api.openFromSearch({ tab: "decisions", id: "D-1" }); }, tab: "decisions" },
    { name: "openList", run: (api) => { api.openList({ tab: "decisions", patch: { id: "D-1" } }); }, tab: "decisions" },
    { name: "openVoiceInput", run: (api) => { api.openVoiceInput({ item: "D-1", full: false }); }, tab: "tasks" },
  ])("use_preview_search_when_open_in_other_tab_keeps_trail ($name)", async ({ run, tab }) => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks&id=T-1", useHook: usePreviewSearch });
    // 実行
    act(() => { run(result.current); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
    expect(router.state.location.state.trail?.items).toEqual(["T-1", "D-1"]);
    // 実行
    act(() => { result.current.backItem(); });
    // 検証
    await waitFor(() => { expect(result.current.search).toMatchObject({ id: "T-1", tab }); });
    expect(result.current.canForward).toBe(true);
    // 実行
    act(() => { result.current.forwardItem(); });
    // 検証
    await waitFor(() => { expect(result.current.search).toMatchObject({ id: "D-1", tab }); });
    expect(result.current.canForward).toBe(false);
  });

  // 詳細の戻るは、移った先の行の検索の値を除外する（正常系）
  test("use_preview_search_when_back_item_clears_search", async () => {
    // 準備
    const { result } = await renderPreviewHook({ path: "/?tab=tasks&id=T-1&search=1&q=%E7%94%BB%E9%9D%A2", useHook: usePreviewSearch });
    act(() => { result.current.openFromSearch({ tab: "tasks", id: "T-2" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("T-2"); });
    // 実行
    act(() => { result.current.backItem(); });
    // 検証
    await waitFor(() => {
      expect(result.current.search.id).toBe("T-1");
      expect(result.current.search.search).toBeUndefined();
    });
    expect(result.current.search.q).toBeUndefined();
  });

  // 今の位置と同じ項目は、履歴に追加し、詳細の履歴に重ねない（正常系）
  test.each<{ name: string; run: (api: Api) => void; full: PreviewSearch["full"] }>([
    { name: "openItem", run: (api) => { api.openItem({ id: "T-2" }); }, full: undefined },
    { name: "openFromSearch", run: (api) => { api.openFromSearch({ tab: "tasks", id: "T-2" }); }, full: undefined },
    { name: "openVoiceInput", run: (api) => { api.openVoiceInput({ item: "T-2", full: true }); }, full: "1" },
  ])("use_preview_search_when_same_item_reopened ($name)", async ({ run, full }) => {
    // 準備
    const { result, router, history } = await renderPreviewHook({ path: "/?tab=tasks", useHook: usePreviewSearch });
    for (const { act: operate, done } of [open("T-1"), open("T-2")]) {
      act(() => { operate(result.current); });
      await waitFor(() => { expect(done(result.current.search)).toBe(true); });
    }
    const before = history.length;
    // 実行（同じ項目を開く）
    act(() => { run(result.current); });
    // 検証
    await waitFor(() => { expect(history.length).toBe(before + 1); });
    // 実行（次の項目を開く）
    act(() => { result.current.openItem({ id: "T-3" }); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("T-3"); });
    expect(router.state.location.state.trail?.items).toEqual(["T-1", "T-2", "T-3"]);
    // 実行・検証（戻る・進むを 2 回ずつ）
    for (const { act: operate, done } of [back("T-2"), back("T-1"), forward("T-2"), forward("T-3")]) {
      act(() => { operate(result.current); });
      await waitFor(() => { expect(done(result.current.search)).toBe(true); });
      if (result.current.search.id === "T-2") expect(result.current.search.full).toBe(full);
    }
  });

  // 同じ項目を開き直すと、移動前の行からも後ろの項目を切り捨てる（正常系）
  test("use_preview_search_when_same_item_reopened_after_browser_back", async () => {
    // 準備
    const { result, router, history } = await renderPreviewHook({ path: "/?tab=tasks", useHook: usePreviewSearch });
    for (const { act: operate, done } of [open("T-1"), open("T-2"), { ...back("T-1"), act: () => { history.back(); } }]) {
      act(() => { operate(result.current); });
      await waitFor(() => { expect(done(result.current.search)).toBe(true); });
    }
    const row = (): { id: string | undefined; items: string[] | undefined; canForward: boolean } => ({
      id: result.current.search.id,
      items: router.state.location.state.trail?.items,
      canForward: result.current.canForward,
    });
    const seq = router.state.location.state.seq ?? 0;
    const expected = { id: "T-1", items: ["T-1"], canForward: false };
    // 実行
    act(() => { result.current.openItem({ id: "T-1" }); });
    // 検証
    await waitFor(() => { expect(router.state.location.state.seq).toBe(seq + 1); });
    expect(row()).toEqual(expected);
    // 実行（ブラウザの戻る操作）
    act(() => { history.back(); });
    // 検証
    await waitFor(() => { expect(router.state.location.state.seq).toBe(seq); });
    expect(row()).toEqual(expected);
  });
});
