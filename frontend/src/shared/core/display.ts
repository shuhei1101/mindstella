// 表示の設定の計算
import type { SettingsDisplay } from "@/shared/api/generated/model";
import { defaultFilters, type Filters } from "@/shared/core/filters";
import type { PreviewTab } from "@/shared/core/preview-search";
import { KIND_KEYS, KIND_SPECS, type Kind } from "@/shared/core/kinds";
import type { Prefs } from "@/shared/stores/prefs-store";
import type { Theme } from "@/shared/stores/theme-store";

/** 区画「詳細に表示するもの」の項目の名前 */
export const MINIMAP_LABEL = "差分のミニマップ";
export const BODY_VIEW_LABELS = { fold: "セクションの折りたたみ" } as const;
const TAB_ORDER_LABEL = "タブの並び順";
const REVIEW_ORDER_LABEL = "コメントの並び";

/** 区画「コメントの入力」の「レビューに追加」の後のフォーカスの名前 */
export const FOCUS_AFTER_ADD_LABEL = "レビューに追加した後のフォーカス";
const SINGLE_KEY_SHORTCUTS_LABEL = "1 文字のショートカット";

/** 区画「お気に入り」の項目の名前 */
export const FAVORITES_FIRST_LABEL = "お気に入りを一番上にする";
export const FAVORITES_ONLY_LABEL = "お気に入りだけを表示する";

/** 表示する種類を、除外した種類の名前で書き込む（全て出すときは「すべて表示」） */
export const kindsText = (kinds: ReadonlySet<Kind>): string => {
  const hidden = KIND_KEYS.filter((kind) => !kinds.has(kind)).map((kind) => KIND_SPECS[kind].label);
  return hidden.length > 0 ? `${hidden.join("・")}を表示しない` : "すべて表示";
};

/** 絞り込みの条件が画面の既定と同じか */
const sameFilters = ({ a, b }: { a: Filters; b: Filters }): boolean => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());

/** この端末で変えている項目の名前（種類・タブの並び順・ライト / ダーク・表の列・絞り込み・差分のミニマップ・本文の見せ方・コメントの並び・「レビューに追加」の後のフォーカスの順） */
export const overrideNames = ({ prefs, theme }: { prefs: Prefs; theme: Theme | null }): string[] => {
  const columns = prefs.columns ?? {};
  const filters = prefs.filters ?? {};
  return [
    ...(prefs.kinds === null || prefs.kinds === undefined ? [] : ["表示する種類"]),
    ...(prefs.tabOrder === null || prefs.tabOrder === undefined ? [] : [TAB_ORDER_LABEL]),
    ...(theme === null ? [] : ["ライト / ダーク"]),
    ...KIND_KEYS.filter((kind) => columns[kind] !== undefined).map((kind) => `表の列（${KIND_SPECS[kind].label}）`),
    ...KIND_KEYS.filter((kind) => filters[kind] !== undefined && !sameFilters({ a: filters[kind], b: defaultFilters(kind as PreviewTab) })).map((kind) => `絞り込み（${KIND_SPECS[kind].label}）`),
    ...(prefs.minimap === false ? [MINIMAP_LABEL] : []),
    ...(prefs.sectionFold === false ? [BODY_VIEW_LABELS.fold] : []),
    ...(prefs.reviewOrder === "oldest" ? [REVIEW_ORDER_LABEL] : []),
    ...(prefs.focusAfterAdd === "input" || prefs.focusAfterAdd === "none" ? [FOCUS_AFTER_ADD_LABEL] : []),
    ...(prefs.singleKeyShortcuts === false ? [SINGLE_KEY_SHORTCUTS_LABEL] : []),
    ...(prefs.favoritesFirst === false ? [FAVORITES_FIRST_LABEL] : []),
    ...(prefs.favoritesOnly === true ? [FAVORITES_ONLY_LABEL] : []),
  ];
};

/** 既定に戻した保存領域の値（`diffSel`・`commentsPinned`・`commentFormClosed`・`favorites` と知らない項目は残し、引き渡した値は変えない） */
export const resetPrefs = (prefs: Record<string, unknown>): Record<string, unknown> => ({
  ...prefs,
  theme: null,
  kinds: null,
  tabOrder: null,
  columns: {},
  filters: {},
  minimap: null,
  reviewOrder: null,
  focusAfterAdd: null,
  singleKeyShortcuts: null,
  sectionFold: null,
  favoritesFirst: null,
  favoritesOnly: null,
});

/** ワークスペースの既定（表示する種類は無ければ全ての種類） */
export const displayDefaults = (display: SettingsDisplay | undefined): { kinds: Kind[] } => ({
  kinds: [...(display?.visible_kinds ?? KIND_KEYS)],
});

/** 「レビューに追加」の後のフォーカスの移動先。上書きが無ければ（自動）端末の主な入力がタッチなら「レビューに追加」、それ以外は入力欄 */
export const focusAfterAddTarget = ({ prefs, coarse }: { prefs: Prefs; coarse: boolean }): "input" | "submit" => {
  if (prefs.focusAfterAdd === "input") return "input";
  if (prefs.focusAfterAdd === "none") return "submit";
  return coarse ? "submit" : "input";
};
