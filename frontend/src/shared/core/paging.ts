// 一覧をページに分ける計算（1 ページの件数・ページの範囲・項目を含むページ）

/** 1 ページに並べる項目の件数。ボードは状態の列ごとの件数 */
export const PAGE_SIZE = 50;

/** 一覧の今のページ。1 ページ目は持たない（URL と保存領域に書き込まないため） */
export type ListPages = {
  /** カード・表の今のページ */
  page?: number | undefined;
  /** ボードの、状態ごとの今のページ */
  pages?: Record<string, number> | undefined;
};

/** 移る先のページ。`status` はボードの列の状態（カード・表では省く） */
export type PageTurn = { page: number; status?: string | undefined };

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

/** 1 ページ目の状態を除く。1 つも残らなければ undefined */
const laterPages = (pages: Record<string, number>): Record<string, number> | undefined => {
  const later = Object.entries(pages).filter(([, page]) => page > 1);
  return later.length === 0 ? undefined : Object.fromEntries(later);
};

/** 今のページを `turn` で書き換えた値。search の書き換えにそのまま使用するため、`page`・`pages` の両方のキーを持つ */
export const pagePatchOf = ({ current, turn }: { current: ListPages; turn: PageTurn }): ListPages => {
  if (turn.status === undefined) return { page: turn.page > 1 ? turn.page : undefined, pages: current.pages };
  return { page: current.page, pages: laterPages({ ...current.pages, [turn.status]: turn.page }) };
};

/** 最後のページを超えるページを、最後のページに置き換えた値。全て収まっていれば null。`status` が null の件数はカード・表の並び */
export const fitPages = ({ current, totals }: { current: ListPages; totals: readonly { status: string | null; total: number }[] }): ListPages | null =>
  totals.reduce<ListPages | null>((fitted, { status, total }) => {
    const page = status === null ? current.page : current.pages?.[status];
    const last = pageCountOf(total);
    if (page === undefined || page <= last) return fitted;
    return pagePatchOf({ current: fitted ?? current, turn: { page: last, ...(status === null ? {} : { status }) } });
  }, null);
