// 詳細の見出しに出す、本文・関連・コメントのアイコンのみの切り替え（詳細パネル・詳細の全画面・CLAUDE.md のペインの見出しに配置する）
import type { ReactNode } from "react";

import type { DetailTab } from "@/shared/stores/prefs-store";

export type DetailTabSwitchProps = {
  tab: DetailTab;
  onTab: (tab: DetailTab) => void;
  /** コメントのタブを出すか（配る書き出しでは出さない） */
  comments: boolean;
  /** コメントのタブの件数。0 のときはバッジを描かない */
  commentCount: number;
  /** 出すタブ。省くと本文・関連・コメントの全て */
  keys?: readonly DetailTab[];
};

/** 今のタブのボタンを押した状態にする */
export const DetailTabSwitch = (_props: DetailTabSwitchProps): ReactNode => {
  throw new Error("DetailTabSwitch は未実装です");
};
