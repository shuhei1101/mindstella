// 表・ボード・カードが今描いている並び（ボードは列ごと）。詳細の一覧の並びの前後に使用し、URL には持たせない
import { create } from "zustand";

type ListOrderState = {
  /** 今描いている並び。表・カードは 1 つ、ボードは列の数だけ。一覧を描いていないときは空 */
  orders: readonly (readonly string[])[];
  /** 描いた並びで置き換える */
  setOrders: (orders: readonly (readonly string[])[]) => void;
  /** 画面を離れたときに空にする（`locating` は変えない） */
  clear: () => void;
  /** 詳細パネルの「一覧で場所を表示する」で、一覧に画面に入る位置までスクロールさせる項目の ID。URL と履歴には持たせない */
  locating: string | null;
  /** 一覧にその項目までスクロールさせる */
  requestLocate: (id: string) => void;
  /** スクロールし終えた（項目が一覧に無かった）ときに解除する */
  finishLocate: () => void;
};

export const useListOrderStore = create<ListOrderState>()((set) => ({
  orders: [],
  setOrders: (orders) => {
    set({ orders });
  },
  clear: () => {
    set({ orders: [] });
  },
  locating: null,
  requestLocate: (id) => {
    set({ locating: id });
  },
  finishLocate: () => {
    set({ locating: null });
  },
}));

/** 並びの中の位置と前後 */
export type Sibling = { position: number; total: number; prev: string | null; next: string | null };

/** 開いている項目を含む並びを探し、位置・件数・前後の ID を返却する。含む並びが無ければ null */
export const siblingOf = (orders: readonly (readonly string[])[], id: string): Sibling | null => {
  for (const order of orders) {
    const index = order.indexOf(id);
    if (index < 0) continue;
    return { position: index + 1, total: order.length, prev: order[index - 1] ?? null, next: order[index + 1] ?? null };
  }
  return null;
};
