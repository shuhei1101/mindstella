import { act, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";

import type { PresetFilter } from "@/shared/core/presets";
import { useScreenFilters } from "@/shared/hooks/use-screen-filters";
import { readListPages, readScreenState, writeListPages, writeScreenState } from "@/shared/stores/screen-state-store";
import { renderPreviewHook } from "@/testing/render";

const INCLUDE_EXCLUDE = { and: [{ field: "tags", op: "eq", values: ["画面"] }, { field: "tags", op: "ne", values: ["廃止"] }] } satisfies PresetFilter;

afterEach(() => {
  sessionStorage.clear();
});

describe("useScreenFilters", () => {
  // URL の条件で開いて保存を書き換える（正常系）
  test("use_screen_filters", async () => {
    // 実行
    const { result } = await renderPreviewHook({ path: "/?tab=decisions&f.status=%E4%BF%9D%E7%95%99", useHook: () => useScreenFilters("decisions") });
    // 検証
    expect(result.current.filters).toEqual({ status: ["保留"] });
    await waitFor(() => { expect(readScreenState().filters?.["decisions"]).toEqual({ status: ["保留"] }); });
  });

  // 保存した条件を URL に書き込む（正常系）
  test("use_screen_filters_when_saved", async () => {
    // 準備
    sessionStorage.setItem("mindmap-filters", JSON.stringify({ filters: { tasks: { status: ["保留"] } } }));
    // 実行
    const { router } = await renderPreviewHook({ path: "/?tab=tasks", useHook: () => useScreenFilters("tasks") });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { status: "保留" } }); });
  });

  // 保存した条件と「どれかを含む」を URL に書き込む（正常系）
  test("use_screen_filters_when_saved_tag_match", async () => {
    // 準備
    sessionStorage.setItem("mindmap-filters", JSON.stringify({ filters: { tasks: { tags: ["画面", "保存"] } }, tagMatch: { tasks: "any" } }));
    // 実行
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks", useHook: () => useScreenFilters("tasks") });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { tags: "画面|保存" }, tagmatch: "any" }); });
    expect(result.current.tagMatch).toBe("any");
  });

  // 既定の条件（正常系）
  test("use_screen_filters_when_default", async () => {
    // 実行
    const { result } = await renderPreviewHook({ path: "/?tab=decisions", useHook: () => useScreenFilters("decisions") });
    // 検証
    expect(result.current.filters).toEqual({ status: ["要見直し", "未決定", "保留", "未整理"] });
  });

  // CLAUDE.md の画面では、条件を適用も保存もしない（正常系）
  test("use_screen_filters_when_claude_md", async () => {
    // 準備
    const saved = JSON.stringify({ filters: { "claude-md": { status: ["保留"] } } });
    sessionStorage.setItem("mindmap-filters", saved);
    // 実行
    const { router } = await renderPreviewHook({ path: "/?tab=claude-md", useHook: () => useScreenFilters("claude-md") });
    // 検証
    await act(() => Promise.resolve());
    expect(router.state.location.search).toEqual({ tab: "claude-md", f: {} });
    expect(sessionStorage.getItem("mindmap-filters")).toBe(saved);
  });

  // タグの組み合わせ方を URL と保存領域に書き込む（正常系）
  test("use_screen_filters_when_tag_match", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks&f.tags=%E7%94%BB%E9%9D%A2", useHook: () => useScreenFilters("tasks") });
    // 実行
    act(() => {
      result.current.setTagMatch("any");
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ tagmatch: "any" }); });
    expect(readScreenState().tagMatch?.["tasks"]).toBe("any");
    // 実行
    act(() => {
      result.current.setTagMatch("all");
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search).not.toHaveProperty("tagmatch"); });
    expect(readScreenState().tagMatch?.["tasks"]).toBe("all");
  });

  // タグを加えて履歴に 1 つ追加する（正常系）
  test("use_screen_filters_when_add_tag", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks&f.tags=%E4%BF%9D%E5%AD%98", useHook: () => useScreenFilters("tasks") });
    const before = router.history.length;
    // 実行
    act(() => {
      result.current.addTag({ tag: "画面" });
    });
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { tags: "保存|画面" } }); });
    act(() => {
      result.current.addTag({ tag: "画面" });
    });
    // 検証
    expect(router.state.location.search).toMatchObject({ f: { tags: "保存|画面" } });
    expect(router.history.length).toBe(before + 1);
  });

  // 同じ画面で戻ると、保存した条件を戻さず解除する（正常系）
  test("use_screen_filters_when_back", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks", useHook: () => useScreenFilters("tasks") });
    act(() => {
      result.current.addTag({ tag: "画面" });
    });
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { tags: "画面" } }); });
    // 実行
    act(() => {
      router.history.back();
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toEqual({ tab: "tasks" }); });
    await waitFor(() => { expect(readScreenState().filters?.["tasks"]).toBeUndefined(); });
    expect(result.current.filters).toEqual({});
  });

  // 戻って URL の条件が無くなった直後は、保存した条件を除くまで、条件が URL と揃っていないことを返却する（正常系）
  test("use_screen_filters_when_settled", async () => {
    // 準備
    const drawn: boolean[] = [];
    const { result, router } = await renderPreviewHook({
      path: "/?tab=tasks",
      useHook: () => {
        const state = useScreenFilters("tasks");
        drawn.push(state.settled);
        return state;
      },
    });
    act(() => {
      result.current.addTag({ tag: "画面" });
    });
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { tags: "画面" } }); });
    expect(result.current.settled).toBe(true);
    drawn.length = 0;
    // 実行
    act(() => {
      router.history.back();
    });
    // 検証
    await waitFor(() => { expect(readScreenState().filters?.["tasks"]).toBeUndefined(); });
    expect(drawn).toContain(false);
    expect(result.current.settled).toBe(true);
  });

  // 概要から加えるとその種類の画面へ移る（正常系）
  test("use_screen_filters_when_overview", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=overview", useHook: () => useScreenFilters("overview") });
    const before = router.history.length;
    // 実行
    act(() => {
      result.current.addTag({ tag: "画面", kindTab: "tasks" });
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ tab: "tasks", f: { tags: "画面" } }); });
    expect(router.history.length).toBe(before + 1);
  });

  // 簡易で表せる式と表せない式を書き分ける（正常系）
  test("use_screen_filters_when_set_tag_expr", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks", useHook: () => useScreenFilters("tasks") });
    const both: PresetFilter = { field: "tags", op: "eq", values: ["画面", "廃止"], match: "all" };
    // 実行
    act(() => {
      result.current.setTagExpr({ expr: both });
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { tags: "画面|廃止" } }); });
    expect(router.state.location.search).not.toHaveProperty("tx");
    // 実行
    act(() => {
      result.current.setTagExpr({ expr: INCLUDE_EXCLUDE });
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toHaveProperty("tx"); });
    expect(router.state.location.search.f ?? {}).toEqual({});
    expect(result.current.tagExpr).toEqual(INCLUDE_EXCLUDE);
  });

  // 式で絞っているときにタグを加える（正常系）
  test("use_screen_filters_when_add_tag_to_expr", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: `/?tab=tasks&tx=${encodeURIComponent(JSON.stringify(INCLUDE_EXCLUDE))}`, useHook: () => useScreenFilters("tasks") });
    const before = router.history.length;
    // 実行
    act(() => {
      result.current.addTag({ tag: "保存" });
    });
    // 検証
    await waitFor(() => { expect(result.current.tagExpr).toEqual({ and: [...INCLUDE_EXCLUDE.and, { field: "tags", op: "eq", values: ["保存"] }] }); });
    expect(router.state.location.search.f ?? {}).toEqual({});
    expect(router.history.length).toBe(before + 1);
  });

  // 式に同じタグの「含む」があるときはタグを加えない（正常系）
  test("use_screen_filters_when_add_same_tag_to_expr", async () => {
    // 準備
    const tx = JSON.stringify(INCLUDE_EXCLUDE);
    const { result, router } = await renderPreviewHook({ path: `/?tab=tasks&tx=${encodeURIComponent(tx)}`, useHook: () => useScreenFilters("tasks") });
    const before = router.history.length;
    // 実行
    act(() => {
      result.current.addTag({ tag: "画面" });
    });
    // 検証
    expect(router.state.location.search.tx).toBe(tx);
    expect(router.history.length).toBe(before);
  });

  // ドロワーからの変更は 1 つずつ追加する（正常系）
  test("use_screen_filters_when_push", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks&f.tags=%E7%94%BB%E9%9D%A2", useHook: () => useScreenFilters("tasks") });
    const before = router.history.length;
    // 実行
    act(() => {
      result.current.setFilters({ filters: { tags: ["画面"], status: ["保留"] }, push: true });
    });
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { status: "保留" } }); });
    act(() => {
      result.current.setTagMatch("any");
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ tagmatch: "any" }); });
    expect(router.history.length).toBe(before + 2);
  });

  // すべて解除は 1 つだけ追加する（正常系）
  test("use_screen_filters_when_clear_all", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks&f.tags=%E7%94%BB%E9%9D%A2&f.status=%E4%BF%9D%E7%95%99&tagmatch=any", useHook: () => useScreenFilters("tasks") });
    const before = router.history.length;
    // 実行
    act(() => {
      result.current.clearAll();
    });
    // 検証
    await waitFor(() => { expect(router.state.location.search.f ?? {}).toEqual({}); });
    expect(router.state.location.search).not.toHaveProperty("tagmatch");
    expect(router.state.location.search).not.toHaveProperty("tx");
    expect(router.history.length).toBe(before + 1);
  });

  // 列の文字の条件は打ち終えた単位で追加する（正常系）
  test("use_screen_filters_when_text_filter", async () => {
    // 準備
    const { result, router } = await renderPreviewHook({ path: "/?tab=tasks", useHook: () => useScreenFilters("tasks") });
    const before = router.history.length;
    // 実行
    act(() => {
      result.current.setTextFilter({ key: "title", text: "画" });
    });
    await waitFor(() => { expect(result.current.filters).toMatchObject({ "~title": ["画"] }); });
    act(() => {
      result.current.setTextFilter({ key: "title", text: "画面" });
    });
    await waitFor(() => { expect(result.current.filters).toMatchObject({ "~title": ["画面"] }); });
    act(() => {
      result.current.commitTextFilter();
    });
    act(() => {
      result.current.setTextFilter({ key: "title", text: "画面の" });
    });
    await waitFor(() => { expect(result.current.filters).toMatchObject({ "~title": ["画面の"] }); });
    // 検証
    expect(router.history.length).toBe(before + 2);
    act(() => {
      router.history.back();
    });
    await waitFor(() => { expect(result.current.filters).toMatchObject({ "~title": ["画面"] }); });
    act(() => {
      router.history.back();
    });
    await waitFor(() => { expect(result.current.filters).not.toHaveProperty("~title"); });
  });

  // 画面へ入ったときの復元ではページを残し、変えたときは外す（正常系）
  test.each([
    { name: "restored", change: false, page: "2", saved: { page: 2 } },
    { name: "changed", change: true, page: "", saved: {} },
  ])("use_screen_filters_when_saved_page ($name)", async ({ change, page, saved }) => {
    // 準備
    writeScreenState({ filters: { docs: { status: ["完成"] } } });
    writeListPages({ tab: "docs", view: "cards", pages: { page: 2 } });
    const { result, router } = await renderPreviewHook({ path: "/?tab=docs&page=2", useHook: () => useScreenFilters("docs") });
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { status: "完成" } }); });
    // 実行
    act(() => { if (change) result.current.setFilters({ filters: { status: ["確認中"] }, push: true }); });
    // 検証
    await waitFor(() => { expect(router.state.location.search).toMatchObject({ f: { status: change ? "確認中" : "完成" } }); });
    expect(String(router.state.location.search.page ?? "")).toBe(page);
    await waitFor(() => { expect(readListPages({ tab: "docs", view: "cards" })).toEqual(saved); });
  });
});
