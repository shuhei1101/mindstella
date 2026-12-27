// SPA の search params（インターフェース定義『SPAを開く』の request）の Zod スキーマと、記録に合わない値を除外する処理
import { z } from "zod";

import { isEmbedded } from "@/shared/core/embedded";
import { statusesOf, type Kind } from "@/shared/core/kinds";
import { docFormatOf, type Item, type RecordIndex } from "@/shared/core/records";
import type { ListPages } from "@/shared/core/paging";
import { parseTagExpr } from "@/shared/core/presets";

/** 一覧の表示形式 */
type ListView = "board" | "cards" | "table";

/** 画面が持つ表示形式。先頭が既定 */
const VIEWS_OF_TAB: Partial<Record<PreviewTab, readonly ListView[]>> = {
  decisions: ["board", "table"],
  tasks: ["board", "table"],
  docs: ["cards", "board", "table"],
  external: ["cards", "board", "table"],
};

/** 種類の項目を並べる画面 → その項目の種類（「外部」タブは資料の項目を並べる） */
const KIND_OF_TAB: Record<string, Kind> = { external: "docs" };

const F_PREFIX = "f.";
const PAGE_PREFIX = "page.";

/** 記録の一覧を持たない画面 */
const LISTLESS_TABS: readonly PreviewTab[] = ["overview", "claude-md", "settings"];

/** 今のページ。2 以上の整数以外は無いものとして扱う */
const PageSchema = z.union([z.number(), z.string().regex(/^\d+$/).transform(Number)]).pipe(z.int().min(2)).optional().catch(undefined);

export const PreviewSearchSchema = z.object({
  tab: z.enum(["overview", "decisions", "tasks", "research", "docs", "external", "claude-md", "terms", "notes", "logs", "settings"]).optional().catch(undefined),
  view: z.enum(["board", "cards", "table"]).optional().catch(undefined),
  id: z.string().regex(/^[DTRAGNL]-\d+$/).optional().catch(undefined),
  full: z.enum(["1"]).optional().catch(undefined),
  h: z.string().optional().catch(undefined),
  diff: z.string().optional().catch(undefined),
  sort: z.string().optional().catch(undefined),
  panel: z.enum(["pending", "comments", "display"]).optional().catch(undefined),
  /** 右のペインに開く CLAUDE.md（一覧の `id`。絶対パスは持たない） */
  rule: z.string().regex(/^[a-z0-9-]+$/).optional().catch(undefined),
  thread: z.string().regex(/^(TH|C)-\d+$/).optional().catch(undefined),
  review: z.enum(["1"]).optional().catch(undefined),
  tstatus: z.enum(["closed", "all"]).optional().catch(undefined),
  ttag: z.string().optional().catch(undefined),
  /** スレッドの一覧の今のページ */
  tpage: PageSchema,
  search: z.enum(["1"]).optional().catch(undefined),
  q: z.string().optional().catch(undefined),
  tagmatch: z.enum(["any"]).optional().catch(undefined),
  /** チェックで表せないタグの式（JSON） */
  tx: z.string().optional().catch(undefined),
  /** カード・表の今のページ */
  page: PageSchema,
  /** ボードの、状態ごとの今のページ */
  pages: z.record(z.string(), z.number()).optional().catch(undefined),
  f: z.record(z.string(), z.string()).catch({}),
});

export type PreviewSearch = z.infer<typeof PreviewSearchSchema>;

/** 開く画面 */
export type PreviewTab = NonNullable<PreviewSearch["tab"]>;

/** `normalizeSearch` の判定に要る値 */
export type SearchContext = {
  index: RecordIndex;
  pendingCount: number;
  visibleKinds: readonly Kind[];
  diffActive: boolean;
  sortColumns: readonly string[];
  /** スレッドとまだ送信していない新規スレッドの ID（スレッドを読み込む前は undefined にして `thread` を除外しない） */
  threadIds?: readonly string[];
  /** スレッドのタグ（スレッドを読み込む前は undefined にして `ttag` を除外しない） */
  threadTags?: readonly string[];
  /** 今の履歴の行が、タブを押して選んだマーカーを持つか */
  tabPicked: boolean;
};

/** 頭が `prefix` のキーを、頭を除いたキーで集める */
const collectPrefixed = ({ search, prefix }: { search: Record<string, unknown>; prefix: string }): Record<string, unknown> =>
  Object.fromEntries(Object.entries(search).filter(([key]) => key.startsWith(prefix)).map(([key, value]) => [key.slice(prefix.length), value]));

/** `f.` で始まるキーを `f`、`page.` で始まるキーを `pages` に集め、ほかのキーと分ける */
const collectPrefixes = (search: Record<string, unknown>): { f: Record<string, string>; pages: Record<string, unknown>; rest: Record<string, unknown> } => ({
  f: Object.fromEntries(Object.entries(collectPrefixed({ search, prefix: F_PREFIX })).map(([key, value]) => [key, String(value)])),
  pages: collectPrefixed({ search, prefix: PAGE_PREFIX }),
  rest: Object.fromEntries(Object.entries(search).filter(([key]) => !key.startsWith(F_PREFIX) && !key.startsWith(PAGE_PREFIX))),
});

/** 状態ごとのページのうち、2 以上の整数だけを残す。1 つも残らなければ undefined */
const parsePages = (values: Record<string, unknown>): Record<string, number> | undefined => {
  const pages = Object.entries(values).flatMap(([status, value]): [string, number][] => {
    const page = PageSchema.parse(value);
    return page === undefined ? [] : [[status, page]];
  });
  return pages.length === 0 ? undefined : Object.fromEntries(pages);
};

/** `f.` と `page.` で始まるキーを `f`・`pages` に集めて検証する */
export const parsePreviewSearch = (search: Record<string, unknown>): PreviewSearch => {
  const { f, pages, rest } = collectPrefixes(search);
  const held = typeof rest["pages"] === "object" && rest["pages"] !== null ? (rest["pages"] as Record<string, unknown>) : {};
  return PreviewSearchSchema.parse({ ...rest, f: { ...f, ...(rest["f"] as Record<string, string> | undefined) }, pages: parsePages({ ...pages, ...held }) });
};

/** search を URL の引数の構造にする（`f` を `f.{列}`、`pages` を `page.{状態}` に展開する） */
const flattenSearch = ({ f, pages, ...rest }: Partial<PreviewSearch>): Record<string, string | number | undefined> => ({
  ...rest,
  ...Object.fromEntries(Object.entries(f ?? {}).map(([key, value]) => [`${F_PREFIX}${key}`, value])),
  ...Object.fromEntries(Object.entries(pages ?? {}).map(([status, page]) => [`${PAGE_PREFIX}${status}`, page])),
});

/** URL の search の文字列を読み込む。値は全て文字列のまま扱う（JSON として読み込まない）。`f.{列}` と `page.{状態}` は `f`・`pages` に集め、まとめての置き換えで除外できるようにする */
export const parseSearchString = (text: string): Record<string, unknown> => {
  const { f, pages, rest } = collectPrefixes(Object.fromEntries(new URLSearchParams(text)));
  return { ...rest, ...(Object.keys(f).length === 0 ? {} : { f }), ...(Object.keys(pages).length === 0 ? {} : { pages }) };
};

/** search を URL の search の文字列にする。値の無い引数は書き込まない */
export const stringifySearchString = (search: Record<string, unknown>): string => {
  const flat = flattenSearch(search);
  const text = new URLSearchParams(Object.entries(flat).flatMap(([key, value]): [string, string][] => (value === undefined ? [] : [[key, String(value)]]))).toString();
  return text === "" ? "" : `?${text}`;
};

/** 記録の一覧を持たない画面（概要・CLAUDE.md・設定）か。画面を指定しない場合は概要 */
export const isListlessTab = (tab: PreviewTab | undefined): boolean => tab === undefined || LISTLESS_TABS.includes(tab);

/** 画面の既定の表示形式。表示形式を切り替えない一覧は表、一覧を持たない画面は null */
export const defaultViewOf = (tab: PreviewTab | undefined): ListView | null => {
  if (tab === undefined || isListlessTab(tab)) return null;
  return VIEWS_OF_TAB[tab]?.[0] ?? "table";
};

/** 画面と表示形式に合わないページを除外した値 */
const listPagesOf = ({ tab, view, page, pages }: Pick<PreviewSearch, "tab" | "view" | "page" | "pages">): ListPages => {
  const shown = view ?? defaultViewOf(tab);
  if (tab === undefined || shown === null) return {};
  if (shown !== "board") return page === undefined ? {} : { page };
  // ボードに列の無い状態は除外する
  const statuses = statusesOf(KIND_OF_TAB[tab] ?? (tab as Kind));
  const columns = Object.entries(pages ?? {}).filter(([status]) => statuses.includes(status));
  return columns.length === 0 ? {} : { pages: Object.fromEntries(columns) };
};

/** その時点の差分を出せるか */
const diffExists = ({ diff, index }: { diff: string; index: RecordIndex }): boolean => {
  const { changes } = index.data;
  // 今回の差分は書き換えが無くても選べる
  if (diff === "turn") return true;
  if (diff === "pending") return changes.pending.added.length + changes.pending.changed.length + (changes.pending.removed ?? []).length > 0;
  return changes.sets.some((set) => set.id === diff);
};

/** その項目を並べる画面。資料で `external` を持つ項目は「外部」タブ、それ以外は種類の画面 */
export const tabOfItem = ({ item, kind }: { item: Item; kind: Kind }): PreviewTab => (kind === "docs" && item.external !== undefined ? "external" : kind);

/** 記録・画面に合わない値を除外する */
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
export const normalizeSearch = ({ search, context }: { search: PreviewSearch; context: SearchContext }): PreviewSearch => {
  const { index, pendingCount, visibleKinds, diffActive, sortColumns, threadIds, threadTags, tabPicked } = context;
  const next: PreviewSearch = { ...search };
  const hidden = next.tab !== undefined && !isListlessTab(next.tab) && !visibleKinds.includes(KIND_OF_TAB[next.tab] ?? (next.tab as Kind));
  // 配る書き出しは CLAUDE.md を持たない
  if (hidden || (next.tab === "settings" && diffActive) || (next.tab === "claude-md" && isEmbedded())) delete next.tab;
  if (next.view !== undefined && !((next.tab === undefined ? undefined : VIEWS_OF_TAB[next.tab]) ?? ["table"]).includes(next.view)) delete next.view;
  const entry = next.id === undefined ? undefined : index.byId.get(next.id);
  if (entry === undefined) delete next.id;
  // 資料のタブと「外部」タブ: 開く資料を並べる画面に置き換える（ほかの外し方と同じく履歴に追加しない）。タブを押して選んだ画面は、押したタブのまま残す
  if (!tabPicked && entry !== undefined && entry.kind === "docs" && (next.tab === "docs" || next.tab === "external")) next.tab = tabOfItem(entry);
  // 右のペインは詳細と CLAUDE.md のどちらか 1 つ。配る書き出しは CLAUDE.md を持たない
  if (next.id !== undefined || isEmbedded()) delete next.rule;
  if (next.id === undefined) {
    delete next.full;
    delete next.h;
  } else if (next.h !== undefined && entry !== undefined && docFormatOf({ item: entry.item, state: index.data.external_docs?.[entry.item.id] }) === "html") {
    delete next.h;
  }
  if (next.diff !== undefined && !diffExists({ diff: next.diff, index })) delete next.diff;
  if (next.sort !== undefined && !sortColumns.includes(next.sort.replace(/^-/, ""))) delete next.sort;
  if (next.panel === "pending" && (pendingCount === 0 || diffActive)) delete next.panel;
  if (next.panel === "comments") {
    if (next.thread !== undefined && threadIds !== undefined && !threadIds.includes(next.thread)) delete next.thread;
    if (next.ttag !== undefined && threadTags !== undefined && !threadTags.includes(next.ttag)) delete next.ttag;
  } else {
    delete next.thread;
    delete next.review;
    delete next.tstatus;
    delete next.ttag;
    delete next.tpage;
  }
  const { page, pages } = listPagesOf(next);
  if (page === undefined) delete next.page;
  if (pages === undefined) delete next.pages;
  else next.pages = pages;
  if (next.search === undefined || next.q?.trim() === "") delete next.q;
  // タグの条件が無い: 組み合わせ方を除外する
  if (next.f["tags"] === undefined) delete next.tagmatch;
  // タグの式として読み込めない値は除外する
  if (next.tx !== undefined && parseTagExpr(next.tx) === null) delete next.tx;
  return next;
};
