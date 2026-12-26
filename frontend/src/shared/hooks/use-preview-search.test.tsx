import { act, waitFor } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import type { PreviewSearch, PreviewTab } from "@/shared/core/preview-search";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRightEntryStore } from "@/shared/stores/right-entry-store";
import { renderPreviewHook } from "@/testing/render";

type Api = ReturnType<typeof usePreviewSearch>;

/** 操作と、その操作が画面に反映されたかの判定 */
type Step = { act: (api: Api) => void; done: (search: PreviewSearch) => boolean };

const open = (id: string): Step => ({ act: (api) => { api.openItem({ id }); }, done: (search) => search.id === id });
const pick = (tab: PreviewTab): Step => ({ act: (api) => { api.setTab(tab); }, done: (search) => search.tab === tab });
const back = (id: string): Step => ({ act: (api) => { api.backItem(); }, done: (search) => search.id === id });
const forward = (id: string): Step => ({ act: (api) => { api.forwardItem(); }, done: (search) => search.id === id });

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

  // ワークスペースルールのペインを開閉する（正常系）
  test("use_preview_search_when_set_rule", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions&id=D-1&panel=comments", useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.setRule({ open: true }); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBe("1"); });
    expect(history.length).toBe(before + 1);
    expect(result.current.search.id).toBeUndefined();
    expect(result.current.search.panel).toBe("comments");
    // 実行（閉じる）
    act(() => { result.current.setRule({ open: false }); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBeUndefined(); });
    // 実行（左のパネルも閉じて開く）
    act(() => { result.current.setRule({ open: true, closePanel: true }); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBe("1"); });
    expect(result.current.search.panel).toBeUndefined();
  });

  // ワークスペースルールのペインを詳細の履歴に積み、戻る・進むで項目と行き来する（正常系）
  test("use_preview_search_when_rule_in_trail", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/?tab=decisions", useHook: usePreviewSearch });
    act(() => { result.current.openItem({ id: "D-1" }); });
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
    const before = history.length;
    // 実行（開く）
    act(() => { result.current.setRule({ open: true }); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBe("1"); });
    expect(history.length).toBe(before + 1);
    expect(result.current.search.id).toBeUndefined();
    expect(result.current.canBack).toBe(true);
    expect(result.current.canForward).toBe(false);
    // 実行（戻る）
    act(() => { result.current.backItem(); });
    // 検証
    await waitFor(() => { expect(result.current.search.id).toBe("D-1"); });
    expect(result.current.search.rule).toBeUndefined();
    expect(result.current.canForward).toBe(true);
    // 実行（進む）
    act(() => { result.current.forwardItem(); });
    // 検証
    await waitFor(() => { expect(result.current.search.rule).toBe("1"); });
    expect(result.current.search.id).toBeUndefined();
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
    { name: "setRule", act: (api) => { api.setRule({ open: true }); }, done: (search) => search.rule === "1", expected: false },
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

  // ワークスペースルールの入力欄を開く（正常系）
  test.each([
    { path: "/?id=D-1&panel=comments", added: 1 },
    { path: "/?rule=1&panel=comments", added: 0 },
  ])("use_preview_search_when_open_voice_rule ($path)", async ({ path, added }) => {
    // 準備
    const { result, history } = await renderPreviewHook({ path, useHook: usePreviewSearch });
    const before = history.length;
    // 実行
    act(() => { result.current.openVoiceInput({ rule: true }); });
    // 検証
    await waitFor(() => { expect(result.current.search.panel).toBeUndefined(); });
    expect(result.current.search.rule).toBe("1");
    expect(result.current.search.id).toBeUndefined();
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
});
