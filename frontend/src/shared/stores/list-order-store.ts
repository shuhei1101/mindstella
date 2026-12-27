// 表・ボード・カードが描いている一覧の、全てのページの並び（ボードは列ごと）。詳細の一覧の並びの前後に使用し、URL には持たせない
import { create } from "zustand";

import { PAGE_SIZE, type PageTurn } from "@/shared/core/paging";
import type { PreviewTab } from "@/shared/core/preview-search";

type ListOrderState = {
  /** 全てのページの並び。表・カードは 1 つ、ボードは列の数だけ。一覧を描いていないときは空 */
  orders: readonly (readonly string[])[];
  /** `orders` と同じ位置の並びの状態。表・カードでは空 */
  statuses: readonly string[];
  /** 描いた一覧の並びで置き換える */
  setOrders: (input: Pick<ListOrderState, "orders" | "statuses">) => void;
  /** 画面を離れたときに空にする（`locating` は変えない） */
  clear: () => void;
  /** 一覧で、画面に入る位置までスクロールしてフォーカスを移す項目の ID と、その項目を描く画面。URL と履歴には持たせない */
  locating: { id: string; tab: PreviewTab } | null;
  /** その画面の一覧に、その項目までのスクロールとフォーカスの移動を依頼する（移る前の画面の一覧は依頼に触らない） */
  requestLocate: (input: { id: string; tab: PreviewTab }) => void;
  /** スクロールし終えた（項目が一覧に無かった）ときに解除する */
  finishLocate: () => void;
};

export const useListOrderStore = create<ListOrderState>()((set) => ({
  orders: [],
  statuses: [],
  setOrders: ({ orders, statuses }) => {
    set({ orders, statuses });
  },
  clear: () => {
    set({ orders: [], statuses: [] });
  },
  locating: null,
  requestLocate: ({ id, tab }) => {
    set({ locating: { id, tab } });
  },
  finishLocate: () => {
    set({ locating: null });
  },
}));

/** 並びの中の位置と前後 */
type Sibling = { position: number; total: number; prev: string | null; next: string | null };

/** 開いている項目を含む並びを探し、位置・件数・前後の ID を返却する。含む並びが無ければ null */
export const siblingOf = ({ orders, id }: { orders: readonly (readonly string[])[]; id: string }): Sibling | null => {
  for (const order of orders) {
    const index = order.indexOf(id);
    if (index < 0) continue;
    return { position: index + 1, total: order.length, prev: order[index - 1] ?? null, next: order[index + 1] ?? null };
  }
  return null;
};

/** 項目のあるページ。ボードでは並びの状態も返却する。どの並びにも無ければ null */
export const pageTurnOf = ({ orders, statuses, id }: Pick<ListOrderState, "orders" | "statuses"> & { id: string }): PageTurn | null => {
  const at = orders.findIndex((order) => order.includes(id));
  const order = orders[at];
  if (order === undefined) return null;
  const page = Math.floor(order.indexOf(id) / PAGE_SIZE) + 1;
  const status = statuses[at];
  return status === undefined ? { page } : { page, status };
};
