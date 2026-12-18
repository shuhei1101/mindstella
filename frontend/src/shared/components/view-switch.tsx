// 表示形式の切り替え（部品設計『表示形式の切り替え.tsx』）。形式ごとに同じ幅のボタンを 1 つのブロックの中につなげて並べ、選んでいる形式を浮き出た確認した目にする
import { Icon, type IconName } from "@/shared/components/icon";
import segmented from "@/shared/styles/segmented.module.css";

import classes from "./view-switch.module.css";

/** 表示形式 */
export type View = "board" | "cards" | "table";

const VIEW_ICON: Record<View, IconName> = { board: "board", cards: "cards", table: "table" };

type ViewSwitchProps = {
  views: { key: View; label: string }[];
  current: View;
  onChange: (key: View) => void;
};

export const ViewSwitch = ({ views, current, onChange }: ViewSwitchProps) => (
  <div role="group" aria-label="表示形式" className={segmented.group}>
    {views.map(({ key, label }) => (
      <button
        key={key}
        type="button"
        data-view={key}
        aria-pressed={key === current}
        onClick={() => {
          if (key !== current) onChange(key);
        }}
        className={`${segmented.item} ${classes.item}`}
      >
        <Icon name={VIEW_ICON[key]} />
        {label}
      </button>
    ))}
  </div>
);
