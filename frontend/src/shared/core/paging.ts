// 一覧をページに分ける計算（1 ページの件数・ページの範囲・項目を含むページ）

/** 1 ページに並べる項目の件数。ボードは状態の列ごとの件数 */
export const PAGE_SIZE = 50;

/** ページの数。項目が無くても 1 */
export const pageCountOf = (total: number): number => Math.max(1, Math.ceil(total / PAGE_SIZE));

/** 範囲を超えるページを、最後のページにする */
const clampPage = ({ page, total }: { page: number; total: number }): number => Math.min(Math.max(1, page), pageCountOf(total));

/** 1 ページの項目と、そのページ */
type Paged<T> = { page: number; items: T[] };

/** 並びから 1 ページの項目を取り出す */
export const pageOf = <T>({ items, page }: { items: readonly T[]; page: number }): Paged<T> => {
  const current = clampPage({ page, total: items.length });
  return { page: current, items: items.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE) };
};

/** `ids` の項目のどれかを含むページ */
export const pagesHaving = ({ order, ids }: { order: readonly string[]; ids: ReadonlySet<string> }): ReadonlySet<number> =>
  new Set(order.flatMap((id, at) => (ids.has(id) ? [Math.floor(at / PAGE_SIZE) + 1] : [])));
