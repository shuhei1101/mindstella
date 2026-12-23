// 選んだ箇所のコメントの起点（部品設計『選んだ箇所のコメントの起点.tsx』）。本文の文章か項目の値を選び終えたときに、選んだ範囲の近くに出すマーカーだけの丸いボタン（コメントと、指定したときは検索）
import type { KeyboardEvent } from "react";

import { Icon, type IconName } from "@/shared/components/icon";

import classes from "./selection-comment.module.css";

type SelectionCommentProps = {
  /** 選んだ範囲の最初と最後の矩形（`Range.getClientRects()`） */
  anchor: { first: DOMRect; last: DOMRect };
  /** 画面の大きさと、本文のスクロール領域の矩形 */
  area: { viewport: { width: number; height: number }; scroller: DOMRect };
  onOpen: () => void;
  /** 選んだ文字列で全体の検索を開く。指定したときだけ検索のボタンを並べる */
  onSearch?: () => void;
  onClose: () => void;
};

/** ボタン 1 つの大きさ（位置を決めるため固定する）。押せる的は高さ 32px 以上 */
const BUTTON_SIZE = 32;

/** ボタンどうしの間の空き */
const BUTTON_SPACING = 4;

/** 選んだ範囲との間の空きと、画面の端から内側に収める幅 */
const BUTTON_GAP = 6;
const SCREEN_EDGE = 8;

/** ボタンの名前（読み上げとツールチップ） */
const COMMENT_NAME = "選んだ箇所にコメント";
const SEARCH_NAME = "選んだ文字列で検索";

type PillButtonProps = {
  name: string;
  icon: IconName;
  onClick: () => void;
  onKeyDown: (event: KeyboardEvent<HTMLButtonElement>) => void;
};

/** 丸いボタン 1 つ。ツールチップは選んだ範囲と反対の側に出す（向きは並びの data-side・data-tip で決める） */
const PillButton = ({ name, icon, onClick, onKeyDown }: PillButtonProps) => (
  <button
    type="button"
    aria-label={name}
    data-part="pill"
    className={classes.pill}
    // 押したときに選択が解除されないよう、ポインターを押した既定の動き（選択の解除）を止める
    onPointerDown={(event) => {
      event.preventDefault();
    }}
    onClick={onClick}
    onKeyDown={onKeyDown}
  >
    <Icon name={icon} />
    {/* ツールチップ。ボタンとの間の空きも外側の要素に含め、ポインターをボタンからツールチップへ動かしてもホバーを保つ */}
    <span aria-hidden="true" className={classes.tipBox}>
      <span data-part="tip" className={classes.tip}>
        {name}
      </span>
    </span>
  </button>
);

export const SelectionComment = ({ anchor, area, onOpen, onSearch, onClose }: SelectionCommentProps) => {
  const count = onSearch === undefined ? 1 : 2;
  const width = count * BUTTON_SIZE + (count - 1) * BUTTON_SPACING;
  const above = anchor.first.top - BUTTON_GAP - BUTTON_SIZE;
  // 画面の端とスクロール領域の上端の内側に収まるか
  const fitsAbove = above >= Math.max(SCREEN_EDGE, area.scroller.top);
  const side = fitsAbove ? "above" : "below";
  const top = fitsAbove ? above : anchor.last.bottom + BUTTON_GAP;
  const edge = fitsAbove ? anchor.first.left : anchor.last.left;
  const left = Math.max(SCREEN_EDGE, Math.min(edge, area.viewport.width - SCREEN_EDGE - width));
  const tipEnd = left + width / 2 > area.viewport.width / 2;
  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>): void => {
    if (event.key !== "Escape") return;
    // 起点だけを閉じる。詳細パネルを閉じる Esc として受けさせない
    event.stopPropagation();
    event.preventDefault();
    onClose();
  };
  return (
    <div role="group" aria-label="選んだ箇所の操作" data-selection-entry data-side={side} data-tip={tipEnd ? "end" : "start"} className={classes.group} style={{ left: `${String(left)}px`, top: `${String(top)}px` }}>
      <PillButton name={COMMENT_NAME} icon="comment" onClick={onOpen} onKeyDown={handleKeyDown} />
      {onSearch === undefined ? null : <PillButton name={SEARCH_NAME} icon="search" onClick={onSearch} onKeyDown={handleKeyDown} />}
    </div>
  );
};
