// 右のパネル（詳細パネルと項目の追加の入力）を、左右のパネルの中と外のどちらから開いたか（保存しない）
import { create } from "zustand";

type RightEntryState = {
  /** 最後に右のパネルを開いた操作。`within` は、詳細パネルか左のパネルの中から開いた場合に真 */
  entry: { within: boolean };
  /** 開いた操作を記録する。続けて同じ値で開いたことも分かるように、毎回別のオブジェクトにする */
  enter: (within: boolean) => void;
};

export const useRightEntryStore = create<RightEntryState>()((set) => ({
  entry: { within: false },
  enter: (within) => { set({ entry: { within } }); },
}));
