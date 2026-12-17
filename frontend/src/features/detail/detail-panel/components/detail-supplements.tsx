// 詳細の中身のうち、見出しの切り替えのボタンで選んだ「本文」「関連」「コメント」の 1 つを描画する
import type { ReactNode } from "react";

import type { DetailTab } from "@/shared/stores/prefs-store";

import classes from "./detail-supplements.module.css";

type DetailSupplementsProps = {
  /** 見出しの切り替えのボタンで選んでいるタブ */
  tab: DetailTab;
  /** 本文（状態・タイトルから本文まで） */
  main: ReactNode;
  /** 関連（リンクと関係する項目） */
  supplements: ReactNode;
  /** レビュー中のコメント。null のときはコメントを選んでいても本文を描画する */
  comments: ReactNode | null;
};

export const DetailSupplements = ({ tab, main, supplements, comments }: DetailSupplementsProps) => {
  const content = { main, related: supplements, comments: comments ?? main }[tab];
  return <div className={classes.supplements}>{content}</div>;
};
