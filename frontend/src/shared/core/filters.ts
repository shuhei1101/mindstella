// 画面ごとの絞り込みの条件の計算
import { toText } from "@/shared/core/format";
import { KIND_KEYS, statusesWith } from "@/shared/core/kinds";
import type { PreviewTab } from "@/shared/core/preview-search";

/** 列の `key` → 選んだ値の配列。`~{列}` は文字の条件 */
export type Filters = Record<string, string[]>;

/** タグの組み合わせ方。`all` は選んだタグを全て持つ行、`any` はどれかを持つ行 */
export type TagMatch = "all" | "any";

/** タグの列の `key` */
export const TAG_FILTER_KEY = "tags";

/** 文字の条件のキーの頭 */
export const TEXT_FILTER_PREFIX = "~";

/** 条件から 1 つのキーを除く */
export const withoutKey = ({ filters, key }: { filters: Filters; key: string }): Filters => Object.fromEntries(Object.entries(filters).filter(([name]) => name !== key));

const toStrings = (value: unknown): string[] => {
  if (Array.isArray(value)) return value.map(String);
  return value === undefined || value === null ? [] : [toText(value)];
};

/** 条件に行が合うかを返却する（条件の中はどれか、条件の間は全て。`tags` は `all` のとき全てを持つ行。`~{列}` は文字の条件） */
export const matchesFilters = ({ row, filters, tagMatch = "all" }: { row: Record<string, unknown>; filters: Filters; tagMatch?: TagMatch }): boolean =>
  Object.entries(filters).every(([key, values]) => {
    if (values.length === 0) return true;
    if (key.startsWith(TEXT_FILTER_PREFIX)) {
      const texts = toStrings(row[key.slice(TEXT_FILTER_PREFIX.length)]).map((text) => text.toLowerCase());
      return values.every((value) => texts.some((text) => text.includes(value.toLowerCase())));
    }
    const cells = toStrings(row[key]);
    // タグを全て持つ行だけ
    if (key === TAG_FILTER_KEY && tagMatch === "all") return values.every((value) => cells.includes(value));
    return values.some((value) => cells.includes(value));
  });

/** 画面の既定の条件を返却する */
export const defaultFilters = (tab: PreviewTab): Filters => {
  const kind = KIND_KEYS.find((each) => each === tab);
  const statuses = kind === undefined ? [] : statusesWith({ kind, role: "default_filter" });
  return statuses.length === 0 ? {} : { status: [...statuses] };
};

/** search の `f` の値を条件にする */
export const filtersFromSearch = (f: Record<string, string>): Filters =>
  Object.fromEntries(Object.entries(f).map(([key, value]) => [key, key.startsWith(TEXT_FILTER_PREFIX) ? [value] : value.split("|")]));

/** 条件を search の `f` の値にする */
export const filtersToSearch = (filters: Filters): Record<string, string> =>
  Object.fromEntries(Object.entries(filters).filter(([, values]) => values.length > 0).map(([key, values]) => [key, values.join("|")]));
