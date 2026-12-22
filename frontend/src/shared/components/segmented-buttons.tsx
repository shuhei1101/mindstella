// 切り替えのボタンの組（部品設計『切り替えのボタンの組.tsx』）。並べたボタンから 1 つを選び、選んだ状態を aria-pressed で伝える
import { Icon, type IconName } from "@/shared/components/icon";

import classes from "./segmented-buttons.module.css";

type SegmentedButtonsProps<T extends string> = {
  /** 組の読み上げの名前 */
  label: string;
  items: readonly { value: T; label: string; icon?: IconName; count?: number }[];
  value: T;
  /** 選んでいるボタンを押した場合も呼ぶ */
  onChange: (value: T) => void;
  variant?: "filled" | "outline";
  /** CSS カスタムプロパティと組の配置を指定するクラス */
  className?: string;
};

export const SegmentedButtons = <T extends string,>({ label, items, value, onChange, variant = "filled", className }: SegmentedButtonsProps<T>) => (
  <div role="group" aria-label={label} data-variant={variant} className={`${classes.group} ${className ?? ""}`}>
    {items.map((item) => (
      <button key={item.value} type="button" data-view={item.value} aria-pressed={item.value === value} onClick={() => { onChange(item.value); }} className={classes.item}>
        {item.icon === undefined ? null : <Icon name={item.icon} />}
        {item.label}
        {item.count === undefined ? null : <span className={classes.count}>{item.count}</span>}
      </button>
    ))}
  </div>
);
