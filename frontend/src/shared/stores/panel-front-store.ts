// 左のパネルと詳細パネルのうち最後に操作した側。重なったときにその側を前に出す（保存しない）
import { create } from "zustand";

/** 重なり順を競う 2 つのパネル */
export type PanelSide = "left" | "detail";

type PanelFrontState = {
  /** 最後に操作した側（どちらもまだ操作していない間は左のパネル） */
  front: PanelSide;
  bringToFront: (side: PanelSide) => void;
};

export const usePanelFrontStore = create<PanelFrontState>()((set, get) => ({
  front: "left",
  bringToFront: (side) => {
    // 同じ側なら状態を変えず、購読する部品を描き直さない
    if (get().front !== side) set({ front: side });
  },
}));
