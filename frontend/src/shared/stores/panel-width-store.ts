// 左のパネルと詳細パネルの幅。確定した幅だけを端末の localStorage に残し、別のタブで開き直しても読み込む
import { create } from "zustand";

import { workspaceKey } from "@/shared/core/workspace-path";

/** 左のパネル（コメントの一覧・保存待ちのパネル・表示の設定）の幅の既定値・最小値・変更の単位と、幅を変更できる画面幅の下限（px） */
export const LEFT_PANEL_WIDTH = { default: 384, min: 320, step: 16, resizableFrom: 901 } as const;

/** 詳細パネルの幅の既定値・最小値・変更の単位と、幅を変更できる画面幅の下限（px） */
export const DETAIL_PANEL_WIDTH = { default: 640, min: 480, step: 16, resizableFrom: 901 } as const;

/** パネルを上限まで広げても、後ろの本文・もう片方のパネルを押して前面へ戻せるように残す余白（px。指の端末で押せる最小の幅） */
export const PANEL_EDGE_GAP = 44;

/** 左のパネルの幅を残す localStorage のキー（workspaceKey で末尾にワークスペースの ID を付ける） */
export const LEFT_PANEL_WIDTH_KEY = "mindmap-left-panel-width";

/** 詳細パネルの幅を残す localStorage のキー（workspaceKey で末尾にワークスペースの ID を付ける） */
export const PANEL_WIDTH_KEY = "mindmap-panel-width";

/** localStorage の値が正の整数ならその数、無いか正の整数でなければ fallback */
export const readStoredWidth = ({ key, fallback }: { key: string; fallback: number }): number => {
  const saved = localStorage.getItem(workspaceKey({ key }));
  return saved !== null && /^[1-9]\d*$/.test(saved) ? Number(saved) : fallback;
};

/** 確定した幅を残す。保存できない（容量・権限）ときは画面に適用した幅だけで続ける */
const storeWidth = ({ key, width }: { key: string; width: number }): void => {
  try {
    localStorage.setItem(workspaceKey({ key }), String(width));
  } catch (error) {
    console.warn("パネルの幅を保存できませんでした", error);
  }
};

/** パネルの外に残す余白（`PANEL_EDGE_GAP`。表示の幅の 1/10 を超える場合は 1/10 の切り捨て） */
export const panelEdgeGap = (viewport: number): number => Math.min(PANEL_EDGE_GAP, Math.floor(viewport / 10));

/** 詳細パネルの上限（表示の幅から余白を引いた幅。左のパネルの幅も本文に残す幅も引かない。下限を下回るときは下限） */
export const detailPanelMax = (viewport: number): number => Math.max(viewport - panelEdgeGap(viewport), DETAIL_PANEL_WIDTH.min);

/** 左のパネルの上限（表示の幅から余白を引いた幅。詳細パネルの幅も本文に残す幅も引かない。下限を下回るときは下限） */
export const leftPanelMax = (viewport: number): number => Math.max(viewport - panelEdgeGap(viewport), LEFT_PANEL_WIDTH.min);

type PanelWidthState = {
  /** このタブで適用した左のパネルの幅（null の間は保存領域の値） */
  leftWidth: number | null;
  /** このタブで適用した詳細パネルの幅（null の間は保存領域の値） */
  detailWidth: number | null;
  setLeftWidth: (width: number) => void;
  commitLeftWidth: (width: number) => void;
  setDetailWidth: (width: number) => void;
  commitDetailWidth: (width: number) => void;
};

export const usePanelWidthStore = create<PanelWidthState>()((set) => ({
  leftWidth: null,
  detailWidth: null,
  setLeftWidth: (width) => { set({ leftWidth: width }); },
  commitLeftWidth: (width) => {
    set({ leftWidth: width });
    storeWidth({ key: LEFT_PANEL_WIDTH_KEY, width });
  },
  setDetailWidth: (width) => { set({ detailWidth: width }); },
  commitDetailWidth: (width) => {
    set({ detailWidth: width });
    storeWidth({ key: PANEL_WIDTH_KEY, width });
  },
}));

/** 左のパネルの今の幅（まだ適用していなければ保存領域の値） */
export const currentLeftWidth = (state: Pick<PanelWidthState, "leftWidth">): number => state.leftWidth ?? readStoredWidth({ key: LEFT_PANEL_WIDTH_KEY, fallback: LEFT_PANEL_WIDTH.default });

/** 詳細パネルの今の幅（まだ適用していなければ保存領域の値） */
export const currentDetailWidth = (state: Pick<PanelWidthState, "detailWidth">): number => state.detailWidth ?? readStoredWidth({ key: PANEL_WIDTH_KEY, fallback: DETAIL_PANEL_WIDTH.default });
