// お気に入りの星のボタン（部品設計『お気に入りの星.tsx』）。押すと項目をお気に入りに登録・解除する。カードの右上と表の星の列に配置する
import { Icon } from "@/shared/components/icon";

import classes from "./favorite-toggle.module.css";

type FavoriteToggleProps = {
  /** 押した項目のタイトル（読み上げの名前に入れる） */
  title: string;
  /** お気に入りに登録しているか */
  on: boolean;
  onToggle: () => void;
  /** 押せないか（配る書き出し） */
  disabled?: boolean;
  className?: string;
};

export const FavoriteToggle = ({ title, on, onToggle, disabled = false, className }: FavoriteToggleProps) => (
  <button
    type="button"
    data-favorite={on ? "on" : "off"}
    aria-pressed={on}
    aria-label={`${title}をお気に入りに登録`}
    data-tooltip={on ? "お気に入りを解除" : "お気に入りに登録"}
    disabled={disabled}
    className={`${classes.toggle} ${className ?? ""}`}
    onClick={(event) => {
      // カード・行を開く操作へ伝えない
      event.stopPropagation();
      onToggle();
    }}
  >
    <Icon name="star" className={classes.star} />
  </button>
);
