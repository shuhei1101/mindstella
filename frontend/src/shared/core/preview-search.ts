// SPA の search params（インターフェース定義『SPAを開く』の request）の Zod スキーマと、記録に合わない値を除外する処理
import { z } from "zod";

import { type Kind } from "@/shared/core/kinds";
import { docFormatOf, type Item, type RecordIndex } from "@/shared/core/records";
import { parseTagExpr } from "@/shared/core/presets";

/** 画面が持つ表示形式 */
const VIEWS_OF_TAB: Record<string, readonly string[]> = {
  decisions: ["board", "table"],
  tasks: ["board", "table"],
  docs: ["cards", "board", "table"],
  external: ["cards", "board", "table"],
};

/** 種類の項目を並べる画面 → その項目の種類（「外部」タブは資料の項目を並べる） */
const KIND_OF_TAB: Record<string, Kind> = { external: "docs" };

const F_PREFIX = "f.";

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
  search: z.enum(["1"]).optional().catch(undefined),
  q: z.string().optional().catch(undefined),
  tagmatch: z.enum(["any"]).optional().catch(undefined),
  /** チェックで表せないタグの式（JSON） */
  tx: z.string().optional().catch(undefined),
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

/** `f.` で始まるキーを `f` に集める */
const collectFilters = (search: Record<string, unknown>): { f: Record<string, string>; rest: Record<string, unknown> } => {
  const f: Record<string, string> = {};
  const rest: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(search)) {
    if (key.startsWith(F_PREFIX)) f[key.slice(F_PREFIX.length)] = String(value);
    else rest[key] = value;
  }
  return { f, rest };
};

/** `f.` で始まるキーを `f` に集めて検証する */
export const parsePreviewSearch = (search: Record<string, unknown>): PreviewSearch => {
  const { f, rest } = collectFilters(search);
  return PreviewSearchSchema.parse({ ...rest, f: { ...f, ...(rest["f"] as Record<string, string> | undefined) } });
};

/** search を URL の引数の構造にする（`f` を `f.{列}` に展開する） */
const flattenSearch = ({ f, ...rest }: PreviewSearch): Record<string, string | undefined> => ({
  ...rest,
  ...Object.fromEntries(Object.entries(f).map(([key, value]) => [`${F_PREFIX}${key}`, value])),
});

/** URL の search の文字列を読み込む。値は全て文字列のまま扱う（JSON として読み込まない）。`f.{列}` は `f` に集め、`f` の置き換えで除外できるようにする */
export const parseSearchString = (text: string): Record<string, unknown> => {
  const { f, rest } = collectFilters(Object.fromEntries(new URLSearchParams(text)));
  return Object.keys(f).length === 0 ? rest : { ...rest, f };
};

/** search を URL の search の文字列にする。値の無い引数は書き込まない */
export const stringifySearchString = (search: Record<string, unknown>): string => {
  const flat = "f" in search ? flattenSearch(search as PreviewSearch) : (search as Record<string, string | undefined>);
  const text = new URLSearchParams(Object.entries(flat).filter((entry): entry is [string, string] => entry[1] !== undefined)).toString();
  return text === "" ? "" : `?${text}`;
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
  const hidden = next.tab !== undefined && next.tab !== "overview" && next.tab !== "settings" && next.tab !== "claude-md" && !visibleKinds.includes(KIND_OF_TAB[next.tab] ?? (next.tab as Kind));
  if (hidden || (next.tab === "settings" && diffActive)) delete next.tab;
  if (next.view !== undefined && !(VIEWS_OF_TAB[next.tab ?? ""] ?? ["table"]).includes(next.view)) delete next.view;
  const entry = next.id === undefined ? undefined : index.byId.get(next.id);
  if (entry === undefined) delete next.id;
  // 資料のタブと「外部」タブ: 開く資料を並べる画面に置き換える（ほかの外し方と同じく履歴に追加しない）。タブを押して選んだ画面は、押したタブのまま残す
  if (!tabPicked && entry !== undefined && entry.kind === "docs" && (next.tab === "docs" || next.tab === "external")) next.tab = tabOfItem(entry);
  // 右のペインは詳細と CLAUDE.md のどちらか 1 つ
  if (next.id !== undefined) delete next.rule;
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
  }
  if (next.search === undefined || next.q?.trim() === "") delete next.q;
  // タグの条件が無い: 組み合わせ方を除外する
  if (next.f["tags"] === undefined) delete next.tagmatch;
  // タグの式として読み込めない値は除外する
  if (next.tx !== undefined && parseTagExpr(next.tx) === null) delete next.tx;
  return next;
};
