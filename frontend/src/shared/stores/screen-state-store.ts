// 画面ごとの絞り込みの条件・タグの組み合わせ方・変更履歴で選んだ時点と、一覧のスクロール位置・今のページを、そのタブの `sessionStorage` で読み書きする
import { useSyncExternalStore } from "react";

import { isEmbedded } from "@/shared/core/embedded";
import type { Filters, TagMatch } from "@/shared/core/filters";
import type { ListPages } from "@/shared/core/paging";
import type { PreviewTab } from "@/shared/core/preview-search";
import { workspaceKey } from "@/shared/core/workspace-path";
import { PREFS_KEY } from "@/shared/stores/theme-store";

/** 絞り込みの条件・タグの組み合わせ方・選んだ時点を持つ sessionStorage のキー */
const SCREEN_STATE_KEY = "mindmap-filters";

/** 一覧のスクロール位置を持つ sessionStorage のキー */
const LIST_SCROLL_KEY = "mindmap-list-scroll";

/** 一覧の今のページを持つ sessionStorage のキー */
const LIST_PAGE_KEY = "mindmap-list-page";

/** 端末の保存領域から削除する、前のバージョンが持っていた項目 */
const LEGACY_KEYS = ["filters", "diffSel"] as const;

/** 画面の一時的な状態 */
export type ScreenState = {
  filters?: Record<string, Filters>;
  tagMatch?: Record<string, TagMatch>;
  /** 画面 → 簡易で表せないタグの条件の式（URL の `tx` と同じ JSON） */
  tagExpr?: Record<string, string>;
  diffSel?: string | null;
};

/** 一覧のスクロール位置 */
type ListScroll = { top: number; left: number };

/** 残した一覧のスクロール位置と、その時点のページ（1 ページ目は持たない） */
type KeptScroll = ListScroll & { pages?: ListPages };

/** 保存領域を使用できない環境・配る書き出しで、開いている間だけ持つ値 */
let memory: ScreenState = {};

/** 保存領域に書き込めない間、開いている間だけ持つページ。書き込めていれば null */
let heldPages: Record<string, ListPages> | null = null;

const listeners = new Set<() => void>();

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);

/** 読み込んだ値のうち、構造の合う項目だけを残す */
const sanitize = (value: unknown): ScreenState => {
  if (!isRecord(value)) return {};
  const state: ScreenState = {};
  if (isRecord(value["filters"])) {
    state.filters = Object.fromEntries(
      Object.entries(value["filters"]).filter((entry): entry is [string, Filters] => isRecord(entry[1]) && Object.values(entry[1]).every((values) => Array.isArray(values) && values.every((item) => typeof item === "string"))),
    );
  }
  if (isRecord(value["tagMatch"])) {
    state.tagMatch = Object.fromEntries(Object.entries(value["tagMatch"]).filter((entry): entry is [string, TagMatch] => entry[1] === "all" || entry[1] === "any"));
  }
  if (isRecord(value["tagExpr"])) {
    state.tagExpr = Object.fromEntries(Object.entries(value["tagExpr"]).filter((entry): entry is [string, string] => typeof entry[1] === "string"));
  }
  if (typeof value["diffSel"] === "string" || value["diffSel"] === null) state.diffSel = value["diffSel"];
  return state;
};

/** 保存領域の JSON の文字列を読み込む。読み込めない・使用できないときは null */
const readText = (): string | null => {
  try {
    return sessionStorage.getItem(workspaceKey({ key: SCREEN_STATE_KEY }));
  } catch {
    return null;
  }
};

const parse = (text: string | null): ScreenState => {
  if (text === null) return {};
  try {
    return sanitize(JSON.parse(text));
  } catch {
    return {};
  }
};

/** 保存領域を使用できる環境か（配る書き出しでは使用しない） */
const usesStorage = (): boolean => {
  if (isEmbedded()) return false;
  try {
    return typeof sessionStorage !== "undefined";
  } catch {
    return false;
  }
};

/** 画面の一時的な状態を読み込む。読み込めない項目は持たないものとして扱う */
export const readScreenState = (): ScreenState => (usesStorage() ? parse(readText()) : memory);

/** 画面の絞り込みを比べる値。条件の並びの順と、`tagMatch` を持たないことと `all` の違いは無視する */
const conditionOf = ({ state, tab }: { state: ScreenState; tab: string }): string => {
  const filters = state.filters?.[tab];
  return JSON.stringify([
    filters === undefined ? null : Object.entries(filters).map(([key, values]) => JSON.stringify([key, [...values].sort()])).sort(),
    state.tagMatch?.[tab] ?? "all",
    state.tagExpr?.[tab] ?? null,
  ]);
};

/** 絞り込みが異なる画面 */
const changedTabs = ({ before, after }: { before: ScreenState; after: ScreenState }): PreviewTab[] => {
  const tabs = new Set([before, after].flatMap((state) => [state.filters, state.tagMatch, state.tagExpr].flatMap((values) => Object.keys(values ?? {}))));
  return ([...tabs] as PreviewTab[]).filter((tab) => conditionOf({ state: before, tab }) !== conditionOf({ state: after, tab }));
};

/** 変えた項目だけを書き込み、ほかの項目を残して購読へ通知する。絞り込みが変わった画面は、保持しているページを削除する */
export const writeScreenState = (patch: Partial<ScreenState>): void => {
  const current = readScreenState();
  const next = { ...current, ...patch };
  for (const tab of changedTabs({ before: current, after: next })) dropListPages(tab);
  if (usesStorage()) {
    try {
      sessionStorage.setItem(workspaceKey({ key: SCREEN_STATE_KEY }), JSON.stringify(next));
    } catch {
      // 書き込めない保存領域: 開いている間だけ持つ
      memory = next;
    }
  } else {
    memory = next;
  }
  for (const listener of listeners) listener();
};

const subscribe = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** 購読の変化を見分ける値（保存領域の文字列とメモリの値の組）。配る書き出しかは描画の中で決める */
const snapshot = (): string => JSON.stringify([readText(), memory]);

/** 購読の値から画面の一時的な状態を取り出す */
const fromSnapshot = (value: string): ScreenState => {
  const [text, held] = JSON.parse(value) as [string | null, ScreenState];
  return usesStorage() ? parse(text) : held;
};

/** 描画の中で画面の一時的な状態を参照する。書き換えると描き直す（`readScreenState` の結果は React Compiler が覚えるので描画では使用しない） */
export const useScreenState = (): ScreenState => fromSnapshot(useSyncExternalStore(subscribe, snapshot));

/** 端末の保存領域に残った絞り込みの条件と選んだ時点を、参照せずに削除する */
export const dropLegacyScreenState = (): void => {
  const key = workspaceKey({ key: PREFS_KEY });
  try {
    const text = localStorage.getItem(key);
    if (text === null) return;
    const value: unknown = JSON.parse(text);
    if (!isRecord(value) || !LEGACY_KEYS.some((name) => name in value)) return;
    localStorage.setItem(key, JSON.stringify(Object.fromEntries(Object.entries(value).filter(([name]) => !(LEGACY_KEYS as readonly string[]).includes(name)))));
  } catch {
    // 読み込めない・書き込めない保存領域: 何もしない
  }
};

const isPage = (value: unknown): value is number => Number.isInteger(value) && Number(value) >= 2;

/** 読み込んだ値のうち、2 以上の整数のページだけを残す */
const sanitizePages = (value: unknown): ListPages => {
  if (!isRecord(value)) return {};
  const columns = Object.entries(isRecord(value["pages"]) ? value["pages"] : {}).filter((entry): entry is [string, number] => isPage(entry[1]));
  return { ...(isPage(value["page"]) ? { page: value["page"] } : {}), ...(columns.length === 0 ? {} : { pages: Object.fromEntries(columns) }) };
};

const isFirstPage = ({ page, pages }: ListPages): boolean => page === undefined && Object.keys(pages ?? {}).length === 0;

/** `{画面}:{表示形式}` ごとのページの全てを読み込む */
const readAllPages = (): Record<string, ListPages> => {
  if (heldPages !== null || !usesStorage()) return heldPages ?? {};
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(workspaceKey({ key: LIST_PAGE_KEY })) ?? "{}");
    return isRecord(value) ? Object.fromEntries(Object.entries(value).map(([key, pages]) => [key, sanitizePages(pages)])) : {};
  } catch {
    return {};
  }
};

const writeAllPages = (all: Record<string, ListPages>): void => {
  heldPages = all;
  if (!usesStorage()) return;
  try {
    sessionStorage.setItem(workspaceKey({ key: LIST_PAGE_KEY }), JSON.stringify(all));
    heldPages = null;
  } catch {
    // 書き込めない保存領域: 開いている間だけ持つ
  }
};

type ListKey = { tab: PreviewTab; view: "board" | "cards" | "table" };

/** 画面と表示形式の今のページを読み込む。無い・読み込めないときと、一覧を持たない画面（`view` が null）は空 */
export const readListPages = ({ tab, view }: { tab: PreviewTab; view: ListKey["view"] | null }): ListPages => (view === null ? {} : (readAllPages()[`${tab}:${view}`] ?? {}));

/** 画面と表示形式の今のページを残す。1 ページ目だけなら、その組のページを削除する */
export const writeListPages = ({ tab, view, pages }: ListKey & { pages: ListPages }): void => {
  const key = `${tab}:${view}`;
  const others = Object.entries(readAllPages()).filter(([name]) => name !== key);
  writeAllPages(Object.fromEntries(isFirstPage(pages) ? others : [...others, [key, sanitizePages(pages)]]));
};

/** 画面の全ての表示形式のページを削除する。`null` は全ての画面 */
export const dropListPages = (tab: PreviewTab | null): void => {
  writeAllPages(tab === null ? {} : Object.fromEntries(Object.entries(readAllPages()).filter(([key]) => !key.startsWith(`${tab}:`))));
};

const isScroll = (value: unknown): value is KeptScroll =>
  isRecord(value) && typeof value["top"] === "number" && typeof value["left"] === "number" && value["top"] >= 0 && value["left"] >= 0;

/** 一覧のスクロール位置の全てを読み込む（構造の合う位置だけ） */
const readScrolls = (): Record<string, KeptScroll> => {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(workspaceKey({ key: LIST_SCROLL_KEY })) ?? "{}");
    if (!isRecord(value)) return {};
    return Object.fromEntries(Object.entries(value).filter((entry): entry is [string, KeptScroll] => isScroll(entry[1])));
  } catch {
    return {};
  }
};

/** 同じページかを比べる値 */
const pagesText = (pages: ListPages): string => {
  const { page, pages: columns } = sanitizePages(pages);
  return JSON.stringify([page ?? null, Object.entries(columns ?? {}).map((entry) => JSON.stringify(entry)).sort()]);
};

/** `{画面}:{表示形式}` のキーのスクロール位置を読み込む。無い・読み込めない・残した時点のページが `pages` と異なるときは null */
export const readListScroll = ({ key, pages }: { key: string; pages: ListPages }): ListScroll | null => {
  const kept = readScrolls()[key];
  if (kept === undefined || pagesText(kept.pages ?? {}) !== pagesText(pages)) return null;
  return { top: kept.top, left: kept.left };
};

/** `{画面}:{表示形式}` のキーのスクロール位置とその時点のページを残し、ほかのキーの位置を残す */
export const writeListScroll = ({ key, pages, position }: { key: string; pages: ListPages; position: ListScroll }): void => {
  const kept: KeptScroll = { ...position, ...(isFirstPage(pages) ? {} : { pages: sanitizePages(pages) }) };
  try {
    sessionStorage.setItem(workspaceKey({ key: LIST_SCROLL_KEY }), JSON.stringify({ ...readScrolls(), [key]: kept }));
  } catch {
    // 書き込めない保存領域では残さない
  }
};
