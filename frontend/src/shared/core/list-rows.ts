// 一覧の行の絞り込み・並べ替え・ドロワーの条件の組み立て
import { toText } from "@/shared/core/format";
import { TAG_FILTER_KEY, TEXT_FILTER_PREFIX, withoutKey, type Filters, type TagMatch } from "@/shared/core/filters";
import { compareIds } from "@/shared/core/records";

/** 列から値を取る定義 */
export type ListColumn<R> = {
  key: string;
  label: string;
  get: (row: R) => unknown;
  /** 値の並びの順（無ければ日本語の順） */
  order?: readonly string[];
};

/** ドロワーの条件 */
type ListGroup = { key: string; label: string; values: { value: string; count: number; hit?: number }[]; mark?: "status" | "kind" | "change" };

/** 絞り込みの「変更」の条件のキー（search の `f` のキー） */
export const CHANGED_FILTER_KEY = "changed";

/** 「変更」の条件のただ 1 つの値 */
export const CHANGED_VALUE = "未読の変更あり";

const LEADING_CONDITION_KEYS = [CHANGED_FILTER_KEY, "task_type", "doc_type", "type", "status", "tags"];

/** 未読の変更がある項目だけが値を持つ「変更」の列（表には出さず、絞り込みとドロワーの条件にだけ使用する） */
export const changedColumn = <R extends { id: string }>(ids: ReadonlySet<string>): ListColumn<R> => ({
  key: CHANGED_FILTER_KEY,
  label: "変更",
  get: (row) => (ids.has(row.id) ? CHANGED_VALUE : null),
});

const valuesOf = <R,>({ column, row }: { column: ListColumn<R>; row: R }): string[] => {
  const value = column.get(row);
  if (value === null || value === undefined) return [];
  return Array.isArray(value) ? value.map(String) : [toText(value)];
};

const compareValues = <R,>({ column, a, b }: { column: ListColumn<R>; a: string; b: string }): number => {
  const { order } = column;
  if (order === undefined) return a.localeCompare(b, "ja");
  const rank = (value: string): number => {
    const index = order.indexOf(value);
    return index < 0 ? order.length : index;
  };
  return rank(a) - rank(b);
};

/** 条件ごとに合う行を返却する（条件の中はどれかに該当すればよく、条件の間は全てに該当する。タグは `tagMatch` が `all` のとき全てを持つ行） */
export const filterRows = <R,>({ rows, columns, filters, tagMatch = "all" }: { rows: readonly R[]; columns: readonly ListColumn<R>[]; filters: Filters; tagMatch?: TagMatch }): R[] => {
  const active = Object.entries(filters).filter(([, values]) => values.length > 0);
  return rows.filter((row) =>
    active.every(([key, wanted]) => {
      const isText = key.startsWith(TEXT_FILTER_PREFIX);
      const columnKey = isText ? key.slice(TEXT_FILTER_PREFIX.length) : key;
      const column = columns.find((candidate) => candidate.key === columnKey);
      if (column === undefined) return true;
      const cells = valuesOf({ column, row });
      if (isText) {
        const lowered = cells.map((cell) => cell.toLowerCase());
        return wanted.every((word) => lowered.some((cell) => cell.includes(word.toLowerCase())));
      }
      // タグを全て持つ行だけ
      if (key === TAG_FILTER_KEY && tagMatch === "all") return wanted.every((value) => cells.includes(value));
      return wanted.some((value) => cells.includes(value));
    }),
  );
};

/** `sort`（降順は頭に `-`）で行を並べ替える。同じ値は元の順 */
export const sortRows = <R,>({ rows, columns, sort }: { rows: readonly R[]; columns: readonly ListColumn<R>[]; sort: string | undefined }): R[] => {
  if (sort === undefined) return [...rows];
  const descending = sort.startsWith("-");
  const key = descending ? sort.slice(1) : sort;
  const column = columns.find((candidate) => candidate.key === key);
  if (column === undefined) return [...rows];
  const direction = descending ? -1 : 1;
  const compare = ({ a, b }: { a: R; b: R }): number => {
    const x = column.get(a);
    const y = column.get(b);
    if (typeof x === "number" && typeof y === "number") return x - y;
    // 連番は数の順（D-10 は D-2 の後）
    if (key === "id" && typeof x === "string" && typeof y === "string") return compareIds(x, y);
    return compareValues({ column, a: valuesOf({ column, row: a }).join(" "), b: valuesOf({ column, row: b }).join(" ") });
  };
  return rows
    .map((row, position) => ({ row, position }))
    .sort((a, b) => direction * compare({ a: a.row, b: b.row }) || a.position - b.position)
    .map(({ row }) => row);
};

/** 今の並べ替えから次の並べ替えを返却する（昇順 → 降順 → 解除） */
export const nextSort = ({ sort, key }: { sort: string | undefined; key: string }): string | undefined => {
  if (sort === key) return `-${key}`;
  return sort === `-${key}` ? undefined : key;
};

/** ドロワーの条件と、値ごとの件数を組む（件数はその条件以外の条件で絞った行で数える） */
export const drawerGroups = <R,>({
  rows,
  columns,
  conditions,
  filters,
  tagMatch = "all",
}: {
  rows: readonly R[];
  columns: readonly ListColumn<R>[];
  conditions: readonly ListColumn<R>[];
  filters: Filters;
  tagMatch?: TagMatch;
}): ListGroup[] => {
  const rank = (key: string): number => {
    const position = LEADING_CONDITION_KEYS.indexOf(key);
    return position < 0 ? LEADING_CONDITION_KEYS.length : position;
  };
  return [...conditions]
    .sort((a, b) => rank(a.key) - rank(b.key))
    .flatMap((column) => {
      const counts = new Map<string, number>();
      for (const row of rows) for (const value of valuesOf({ column, row })) counts.set(value, 0);
      for (const row of filterRows({ rows, columns, filters: withoutKey({ filters, key: column.key }), tagMatch })) {
        for (const value of valuesOf({ column, row })) counts.set(value, (counts.get(value) ?? 0) + 1);
      }
      // 「変更」の条件は、未読の変更が 0 件でも値を残す
      if (column.key === CHANGED_FILTER_KEY && counts.size === 0) counts.set(CHANGED_VALUE, 0);
      if (counts.size === 0) return [];
      const values = [...counts].map(([value, count]) => ({ value, count })).sort((a, b) => compareValues({ column, a: a.value, b: b.value }));
      const mark = column.key === CHANGED_FILTER_KEY ? ({ mark: "change" } as const) : column.key === "status" ? ({ mark: "status" } as const) : column.key === "type" ? ({ mark: "kind" } as const) : {};
      return [{ key: column.key, label: column.label, values, ...mark }];
    });
};
