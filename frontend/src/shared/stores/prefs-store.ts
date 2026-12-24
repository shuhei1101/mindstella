// 表の列・ピン留め・差分のミニマップ・本文の見せ方・絞り込みの条件・表示する種類・タブの並び順・コメントの一覧のピン止め・レビュー中のコメントの並び・詳細のコメントの入力の開閉・「レビューに追加」の後のフォーカスを、`localStorage` のキーで読み書きする（インターフェース定義『SPAを開く』の制約「端末の保存領域」）
import { useSyncExternalStore } from "react";
import { create } from "zustand";

import { focusAfterAddTarget } from "@/shared/core/display";
import type { Filters } from "@/shared/core/filters";
import type { Kind } from "@/shared/core/kinds";
import type { SectionMemory, SectionState } from "@/shared/core/markdown-decorate";
import type { MovableTab } from "@/shared/core/tab-order";
import { workspaceKey } from "@/shared/core/workspace-path";
import { PREFS_KEY } from "@/shared/stores/theme-store";

/** 種類ごとの表示する列とピン留め */
type TablePrefs = { hidden: string[]; pinTo: string | null };

/** 画面が読み書きする `mindmap-preview` の値の項目 */
export type Prefs = {
  columns?: Record<string, TablePrefs>;
  filters?: Record<string, Filters>;
  diffSel?: string | null;
  minimap?: false | null;
  sectionFold?: false | null;
  kinds?: Kind[] | null;
  /** 概要を除くタブの並び順の上書き。null・無しは既定の並び */
  tabOrder?: MovableTab[] | null;
  commentsPinned?: true | null;
  reviewOrder?: "oldest" | null;
  commentFormClosed?: true | null;
  /** 「レビューに追加」の後のフォーカスの上書き。null・無しは自動（端末の主な入力で決める） */
  focusAfterAdd?: "input" | "none" | null;
  /** 1 文字のショートカット（一覧の並びの前後の `j`・`k`）を使用しない上書き。null・無しは使用する */
  singleKeyShortcuts?: false | null;
  /** 前のバージョンでお気に入りに登録した項目の ID（キーがワークスペースごとなので、そのワークスペースの項目だけ）。参照するのは移し替えだけで、全件を移したらキーを削除する */
  favorites?: string[] | undefined;
  /** カードの一覧でお気に入りを先頭に並べない上書き。null・無しは先頭に並べる */
  favoritesFirst?: false | null;
  /** お気に入りの項目だけを表示する上書き。null・無しは全ての項目を表示する */
  favoritesOnly?: true | null;
};

/** 詳細パネル・詳細の全画面で見出しの切り替えのボタンが選ぶタブ（本文のスクロール位置を持つ単位） */
export type DetailTab = "main" | "related" | "comments";

/** 配列でないオブジェクトか */
const isPlainObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);

/** 詳細の本文をスクロールした位置を残す sessionStorage のキー */
const BODY_SCROLL_KEY = "mindmap-body-scroll";

/** 本文のセクションの開閉を残す sessionStorage のキー */
const BODY_SECTIONS_KEY = "mindmap-body-sections";

/** sessionStorage のキーが持つ JSON のオブジェクトを読み込む（読み込めない・オブジェクトでないときは空） */
const readSessionObject = (key: string): Record<string, unknown> => {
  try {
    const parsed: unknown = JSON.parse(sessionStorage.getItem(workspaceKey({ key })) ?? "{}");
    return isPlainObject(parsed) ? parsed : {};
  } catch {
    return {};
  }
};

/** 保存領域の位置の一覧（項目の ID → タブごとの位置。前のバージョンの項目の ID ごとの数も残す） */
type BodyScrolls = Record<string, unknown>;

const readBodyScrollsRaw = (): BodyScrolls => readSessionObject(BODY_SCROLL_KEY);

/** 項目の値をタブごとの位置にする（数は本文のタブの位置として扱う） */
const tabScrollsOf = (value: unknown): Partial<Record<DetailTab, unknown>> => {
  if (typeof value === "number") return { main: value };
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value : {};
};

/** 項目とタブの組の本文をスクロールした位置を読み込む（0 以上の数だけを返却する） */
export const readBodyScroll = ({ id, tab }: { id: string; tab: DetailTab }): number | undefined => {
  const top = tabScrollsOf(readBodyScrollsRaw()[id])[tab];
  return typeof top === "number" && top >= 0 ? top : undefined;
};

/** 項目とタブの組の本文をスクロールした位置を残す（ほかの項目・タブの位置は残す） */
export const writeBodyScroll = ({ id, tab, top }: { id: string; tab: DetailTab; top: number }): void => {
  try {
    const scrolls = readBodyScrollsRaw();
    sessionStorage.setItem(workspaceKey({ key: BODY_SCROLL_KEY }), JSON.stringify({ ...scrolls, [id]: { ...tabScrollsOf(scrolls[id]), [tab]: top } }));
  } catch {
    // 書き込めない保存領域では残さない
  }
};

/** 値が開閉の記録の構造か */
const isSectionState = (value: unknown): value is SectionState =>
  isPlainObject(value) && typeof value["open"] === "boolean" && (value["marker"] === "open" || value["marker"] === "closed");

/** 項目 1 つの本文の、セクションの開閉の記録を読み書きする関数の組を返却する（構造が合わない記録は無いものとして扱う） */
export const bodySectionMemory = (id: string): SectionMemory => {
  const read = (): Record<string, SectionState> => {
    const sections = readSessionObject(BODY_SECTIONS_KEY)[id];
    if (!isPlainObject(sections)) return {};
    return Object.fromEntries(Object.entries(sections).filter((entry): entry is [string, SectionState] => isSectionState(entry[1])));
  };
  return {
    read,
    write: ({ heading, state }) => {
      try {
        sessionStorage.setItem(workspaceKey({ key: BODY_SECTIONS_KEY }), JSON.stringify({ ...readSessionObject(BODY_SECTIONS_KEY), [id]: { ...read(), [heading]: state } }));
      } catch {
        // 書き込めない保存領域では残さない
      }
    },
  };
};

/** 保存領域の JSON の文字列を読み込む（読み込めなければ空） */
const parsePrefs = (text: string | null): Record<string, unknown> => {
  try {
    const value: unknown = JSON.parse(text ?? "{}");
    return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
};

const readAll = (): Record<string, unknown> => parsePrefs(localStorage.getItem(workspaceKey({ key: PREFS_KEY })));

/** 保存領域の JSON を読み込み、読み込めない項目は持たないものとして扱う */
export const readPrefs = (): Prefs => readAll();

const listeners = new Set<() => void>();

/** 変えた項目だけを書き込み、ほかの項目を残す */
export const writePrefs = (patch: Partial<Prefs>): void => {
  localStorage.setItem(workspaceKey({ key: PREFS_KEY }), JSON.stringify({ ...readAll(), ...patch }));
  for (const listener of listeners) listener();
};

const subscribe = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** 描画の中で端末の保存領域を読み込む。書き換えると描き直す（`readPrefs` の結果は React Compiler が覚えるので描画では使用しない） */
export const usePrefs = (): Prefs => parsePrefs(useSyncExternalStore(subscribe, () => localStorage.getItem(workspaceKey({ key: PREFS_KEY }))));

/** 端末の主な入力がタッチかのメディアクエリ */
const COARSE_QUERY = "(pointer: coarse)";

const subscribeCoarse = (listener: () => void): (() => void) => {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const media = window.matchMedia(COARSE_QUERY);
  media.addEventListener("change", listener);
  return () => { media.removeEventListener("change", listener); };
};

/** 端末の主な入力がタッチか。変わったら描き直す（matchMedia を持たない環境はタッチでない） */
export const usePointerCoarse = (): boolean =>
  useSyncExternalStore(subscribeCoarse, () => typeof window.matchMedia === "function" && window.matchMedia(COARSE_QUERY).matches);

/** 溜めた・送信した後のフォーカスの移動先（上書きと端末の主な入力で決める） */
export const useFocusAfterAddTarget = (): "input" | "submit" => focusAfterAddTarget({ prefs: usePrefs(), coarse: usePointerCoarse() });

type PrefsState = {
  prefs: Prefs;
  /** 項目を書き換え、保存領域に残す */
  update: (patch: Partial<Prefs>) => void;
};

export const usePrefsStore = create<PrefsState>()((set) => ({
  prefs: readPrefs(),
  update: (patch) => {
    writePrefs(patch);
    set({ prefs: readPrefs() });
  },
}));
