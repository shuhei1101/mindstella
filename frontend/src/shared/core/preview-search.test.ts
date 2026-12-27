import { afterEach, describe, expect, test } from "vitest";

import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { defaultViewOf, isListlessTab, normalizeSearch, parsePreviewSearch, parseSearchString, type PreviewSearch, type SearchContext, stringifySearchString, tabOfItem } from "@/shared/core/preview-search";
import type { MindmapData } from "@/shared/core/records";
import { buildIndex } from "@/shared/core/records";

const empty = { decisions: [], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [] };
const data = {
  ...empty,
  derived: { ready: [] },
  decisions: [{ id: "D-1", title: "D-1の題", status: "未決定" }],
  tasks: [{ id: "T-1", title: "T-1の題", status: "進行中" }],
  docs: [{ id: "A-1", title: "A-1の題", body: "docs/A-1.html" }],
  changes: { last_seq: 1, sets: [{ id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "", until_seq: 1, added: [], changed: [] }], pending: { added: [], changed: [] } },
} as unknown as MindmapData;

const context = (patch: Partial<SearchContext> = {}): SearchContext => ({
  index: buildIndex(data),
  pendingCount: 1,
  visibleKinds: ["decisions", "tasks", "research", "docs", "terms", "notes", "logs"],
  diffActive: false,
  sortColumns: ["id", "title"],
  threadIds: ["TH-1", "C-1"],
  threadTags: ["画面"],
  tabPicked: false,
  ...patch,
});

const search = (patch: Partial<PreviewSearch>): PreviewSearch => ({ f: {}, ...patch });

afterEach(() => {
  document.body.replaceChildren();
  resetEmbeddedDataForTest();
});

describe("parsePreviewSearch", () => {
  // 2 以上の整数のみをページとして受ける（正常系）
  test.each([
    { raw: "2", expected: 2 },
    { raw: 2, expected: 2 },
    { raw: "1", expected: undefined },
    { raw: "0", expected: undefined },
    { raw: "-1", expected: undefined },
    { raw: "2.5", expected: undefined },
    { raw: "abc", expected: undefined },
    { raw: "", expected: undefined },
  ])("parse_preview_search_when_page ($raw)", ({ raw, expected }) => {
    // 実行
    const parsed = parsePreviewSearch({ page: raw, tpage: raw });
    // 検証
    expect([parsed.page, parsed.tpage]).toEqual([expected, expected]);
  });

  // 状態ごとのページは、合わない値を状態ごとに除く（正常系）
  test("parse_preview_search_when_page (pages)", () => {
    // 実行・検証
    expect(parsePreviewSearch({ "page.完了": "2", "page.保留": "abc" }).pages).toEqual({ 完了: 2 });
    expect(parsePreviewSearch({ "page.保留": "1" }).pages).toBeUndefined();
  });

  // 決めた値を受ける（正常系）
  test("parse_preview_search", () => {
    // 実行
    const parsed = parsePreviewSearch({ tab: "decisions", view: "table", "f.status": "要見直し" });
    // 検証
    expect(parsed.tab).toBe("decisions");
    expect(parsed.view).toBe("table");
    expect(parsed.f).toEqual({ status: "要見直し" });
  });

  // 決めた値以外は落とす（正常系）
  test("parse_preview_search_when_unknown", () => {
    // 実行
    const parsed = parsePreviewSearch({ tab: "unknown", full: "true" });
    // 検証
    expect(parsed.tab).toBeUndefined();
    expect(parsed.full).toBeUndefined();
  });

  // 削除したネットワーク・検討事項のマップを指す値は落とす（正常系）
  test.each([
    { name: "graph", raw: { tab: "graph" }, tab: undefined },
    { name: "map", raw: { tab: "decisions", view: "map" }, tab: "decisions" },
  ])("parse_preview_search_when_removed_view ($name)", ({ raw, tab }) => {
    // 実行
    const parsed = parsePreviewSearch(raw);
    // 検証
    expect(parsed.tab).toBe(tab);
    expect(parsed.view).toBeUndefined();
  });
});

describe("parseSearchString", () => {
  // `f.{列}` を `f` に集める（正常系）
  test("parse_search_string", () => {
    // 実行
    const parsed = parseSearchString("?tab=decisions&f.status=%E4%BF%9D%E7%95%99");
    // 検証
    expect(parsed).toEqual({ tab: "decisions", f: { status: "保留" } });
  });
});

describe("parseSearchString と stringifySearchString", () => {
  // `page.{状態}` を集め、書き戻すと元の URL と同じ意味になる（正常系）
  test("parse_search_string_when_pages", () => {
    // 実行
    const parsed = parsePreviewSearch(parseSearchString("?tab=tasks&page.完了=2"));
    const written = stringifySearchString(parsed);
    // 検証
    expect(parsed.pages).toEqual({ 完了: 2 });
    expect(new URLSearchParams(written).get("page.完了")).toBe("2");
    expect(parsePreviewSearch(parseSearchString(written))).toEqual(parsed);
  });
});

describe("defaultViewOf", () => {
  // 画面ごとの既定（正常系）
  test.each([
    { tab: "tasks", expected: "board" },
    { tab: "docs", expected: "cards" },
    { tab: "external", expected: "cards" },
    { tab: "research", expected: "table" },
    { tab: "settings", expected: null },
    { tab: "claude-md", expected: null },
    { tab: undefined, expected: null },
  ] as const)("default_view_of ($tab)", ({ tab, expected }) => {
    // 実行・検証
    expect(defaultViewOf(tab)).toBe(expected);
  });
});

describe("isListlessTab", () => {
  // 記録の一覧を持たない画面のみを真にする（正常系）
  test.each([
    { tab: "overview", expected: true },
    { tab: "settings", expected: true },
    { tab: "claude-md", expected: true },
    { tab: "tasks", expected: false },
    { tab: "external", expected: false },
  ] as const)("is_listless_tab ($tab)", ({ tab, expected }) => {
    // 実行・検証
    expect(isListlessTab(tab)).toBe(expected);
  });
});

describe("normalizeSearch", () => {
  // 画面と表示形式に合わないページを外す（正常系）
  test.each<{ name: string; patch: Partial<PreviewSearch>; expected: Pick<PreviewSearch, "page" | "pages"> }>([
    { name: "overview", patch: { page: 2 }, expected: {} },
    { name: "settings", patch: { tab: "settings", page: 2 }, expected: {} },
    { name: "board", patch: { tab: "tasks", page: 2 }, expected: {} },
    { name: "table", patch: { tab: "tasks", view: "table", page: 2, pages: { 完了: 2 } }, expected: { page: 2 } },
    { name: "unknown_status", patch: { tab: "tasks", pages: { 完了: 2, 無い状態: 2 } }, expected: { pages: { 完了: 2 } } },
    { name: "research", patch: { tab: "research", page: 2 }, expected: { page: 2 } },
    { name: "external", patch: { tab: "external", page: 2 }, expected: { page: 2 } },
  ])("normalize_search_when_page_mismatched ($name)", ({ patch, expected }) => {
    // 実行
    const { page, pages } = normalizeSearch({ search: search(patch), context: context() });
    // 検証
    expect({ page, pages }).toEqual(expected);
  });

  // コメントの一覧を開いていない間の tpage（正常系）
  test.each<{ name: string; patch: Partial<PreviewSearch>; expected: number | undefined }>([
    { name: "closed", patch: { tpage: 2 }, expected: undefined },
    { name: "pending", patch: { panel: "pending", tpage: 2 }, expected: undefined },
    { name: "comments", patch: { panel: "comments", tpage: 2 }, expected: 2 },
  ])("normalize_search_when_thread_page ($name)", ({ patch, expected }) => {
    // 実行・検証
    expect(normalizeSearch({ search: search(patch), context: context() }).tpage).toBe(expected);
  });

  // タグの式として読み込めない tx（正常系）
  test.each([["{"], ['{"field":"tags","op":"gt","values":[]}']])("normalize_search_when_tx_invalid %s", (tx) => {
    expect(normalizeSearch({ search: search({ tab: "tasks", tx }), context: context() }).tx).toBeUndefined();
  });

  // 画面が持たない形式（正常系）
  test("normalize_search_when_view_mismatched", () => {
    expect(normalizeSearch({ search: search({ tab: "tasks", view: "cards" }), context: context() }).view).toBeUndefined();
  });

  // 記録に無い項目（正常系）
  test("normalize_search_when_item_missing", () => {
    // 実行
    const result = normalizeSearch({ search: search({ id: "T-99", full: "1", h: "決め方" }), context: context() });
    // 検証
    expect(result.id).toBeUndefined();
    expect(result.full).toBeUndefined();
    expect(result.h).toBeUndefined();
  });

  // 記録に無い時点（正常系）
  test("normalize_search_when_diff_missing", () => {
    expect(normalizeSearch({ search: search({ diff: "V-99" }), context: context() }).diff).toBeUndefined();
  });

  // 保存待ちが 0 件（正常系）
  test("normalize_search_when_no_pending", () => {
    expect(normalizeSearch({ search: search({ panel: "pending" }), context: context({ pendingCount: 0 }) }).panel).toBeUndefined();
  });

  // 無いスレッド（正常系）
  test("normalize_search_when_thread_missing", () => {
    expect(normalizeSearch({ search: search({ panel: "comments", thread: "TH-99" }), context: context() })).toEqual(search({ panel: "comments" }));
  });

  // 詳細と CLAUDE.md の両方があるときと、決めた書式に合わない値は外す（正常系）
  test.each([
    { name: "with_id", raw: { id: "D-1", rule: "local" }, expected: undefined },
    { name: "local", raw: { rule: "local" }, expected: "local" },
    { name: "ancestor", raw: { rule: "3f9a1c0b7e42" }, expected: "3f9a1c0b7e42" },
    { name: "path", raw: { rule: "../a" }, expected: undefined },
  ])("normalize_search_when_rule ($name)", ({ raw, expected }) => {
    // 実行・検証
    expect(normalizeSearch({ search: parsePreviewSearch(raw), context: context() }).rule).toBe(expected);
  });

  // 配る書き出しでは CLAUDE.md のタブとペインを開かない（正常系）
  test("normalize_search_when_rule (embedded)", () => {
    // 準備
    const element = document.createElement("script");
    element.type = "application/json";
    element.id = "mindmap-data";
    element.textContent = '{"settings":{}}';
    document.body.append(element);
    // 実行
    const result = normalizeSearch({ search: search({ tab: "claude-md", rule: "local" }), context: context() });
    // 検証
    expect([result.tab, result.rule]).toEqual([undefined, undefined]);
  });

  // コメントの一覧を開いていない（正常系）
  test("normalize_search_when_comments_closed", () => {
    // 実行
    const result = normalizeSearch({ search: search({ tab: "decisions", thread: "TH-1", review: "1" }), context: context() });
    // 検証
    expect(result.thread).toBeUndefined();
    expect(result.review).toBeUndefined();
  });

  // 無いタグ（正常系）
  test("normalize_search_when_tag_missing", () => {
    expect(normalizeSearch({ search: search({ panel: "comments", ttag: "無いタグ" }), context: context() }).ttag).toBeUndefined();
  });

  // 表示しない種類（正常系）
  test("normalize_search_when_kind_hidden", () => {
    expect(normalizeSearch({ search: search({ tab: "notes" }), context: context({ visibleKinds: ["decisions"] }) }).tab).toBeUndefined();
  });

  // 差分の表示中の設定の画面（正常系）
  test("normalize_search_when_settings_in_diff", () => {
    expect(normalizeSearch({ search: search({ tab: "settings" }), context: context({ diffActive: true }) }).tab).toBeUndefined();
  });

  // 差分の表示中の保存待ちのパネル（正常系）
  test("normalize_search_when_panel_in_diff", () => {
    expect(normalizeSearch({ search: search({ panel: "pending" }), context: context({ diffActive: true }) }).panel).toBeUndefined();
  });

  // 表に無い列（正常系）
  test("normalize_search_when_sort_unknown", () => {
    expect(normalizeSearch({ search: search({ sort: "unknown" }), context: context() }).sort).toBeUndefined();
  });

  // 本文が HTML の資料（正常系）
  test("normalize_search_when_html_body", () => {
    // 実行
    const result = normalizeSearch({ search: search({ id: "A-1", h: "決め方" }), context: context() });
    // 検証
    expect(result.id).toBe("A-1");
    expect(result.h).toBeUndefined();
  });

  // タグの条件が無い組み合わせ方（正常系）
  test("normalize_search_when_tagmatch_without_tags", () => {
    expect(normalizeSearch({ search: search({ tab: "tasks", tagmatch: "any" }), context: context() }).tagmatch).toBeUndefined();
  });

  // 検索を開いていない言葉（正常系）
  test("normalize_search_when_query_without_search", () => {
    expect(normalizeSearch({ search: search({ q: "画面" }), context: context() }).q).toBeUndefined();
  });

  // 空白だけの言葉（正常系）
  test("normalize_search_when_query_blank", () => {
    // 実行
    const result = normalizeSearch({ search: search({ search: "1", q: " " }), context: context() });
    // 検証
    expect(result.search).toBe("1");
    expect(result.q).toBeUndefined();
  });

  // `tab` と `id` の資料の種類が合わなければ `tab` を置き換え、資料を表示しなければ `external` を外す（正常系）
  test.each([
    { name: "docs_with_external", patch: { tab: "docs", id: "A-2" }, visibleKinds: undefined, expected: "external" },
    { name: "external_with_workspace_doc", patch: { tab: "external", id: "A-1" }, visibleKinds: undefined, expected: "docs" },
    { name: "external_with_external", patch: { tab: "external", id: "A-2" }, visibleKinds: undefined, expected: "external" },
    { name: "docs_hidden", patch: { tab: "external" }, visibleKinds: ["decisions"], expected: undefined },
  ] as const)("normalize_search_when_external_tab ($name)", ({ patch, visibleKinds, expected }) => {
    // 準備
    const withExternal = { ...data, docs: [{ id: "A-1", title: "A-1の題" }, { id: "A-2", title: "A-2の題", external: { source: "ext", ref: "develop", path: "docs/a.md" } }] } as unknown as MindmapData;
    // 実行
    const result = normalizeSearch({ search: search(patch), context: context({ index: buildIndex(withExternal), ...(visibleKinds === undefined ? {} : { visibleKinds: [...visibleKinds] }) }) });
    // 検証
    expect(result.tab).toBe(expected);
  });

  // タブを押して選んだ行では `tab` を置き換えず、資料を表示しない場合の `external` は除外する（正常系）
  test.each([
    { name: "docs_with_external", patch: { tab: "docs", id: "A-2" }, visibleKinds: undefined, expected: "docs" },
    { name: "external_with_workspace_doc", patch: { tab: "external", id: "A-1" }, visibleKinds: undefined, expected: "external" },
    { name: "docs_hidden", patch: { tab: "external", id: "A-2" }, visibleKinds: ["decisions"], expected: undefined },
  ] as const)("normalize_search_when_tab_picked ($name)", ({ patch, visibleKinds, expected }) => {
    // 準備
    const withExternal = { ...data, docs: [{ id: "A-1", title: "A-1の題" }, { id: "A-2", title: "A-2の題", external: { source: "ext", ref: "develop", path: "docs/a.md" } }] } as unknown as MindmapData;
    // 実行
    const result = normalizeSearch({ search: search(patch), context: context({ index: buildIndex(withExternal), tabPicked: true, ...(visibleKinds === undefined ? {} : { visibleKinds: [...visibleKinds] }) }) });
    // 検証
    expect(result.tab).toBe(expected);
    expect(result.id).toBe(patch.id);
  });
});

describe("tabOfItem", () => {
  // 外部の資料は「外部」タブ、ほかは種類の画面（正常系）
  test.each([
    { name: "external_doc", item: { id: "A-2", title: "外部", external: { source: "ext", ref: "develop", path: "docs/a.md" } }, kind: "docs", expected: "external" },
    { name: "workspace_doc", item: { id: "A-1", title: "資料" }, kind: "docs", expected: "docs" },
    { name: "decision", item: { id: "D-1", title: "検討事項" }, kind: "decisions", expected: "decisions" },
  ] as const)("tab_of_item ($name)", ({ item, kind, expected }) => {
    // 実行・検証
    expect(tabOfItem({ item: item, kind })).toBe(expected);
  });
});
