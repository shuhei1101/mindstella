// 表示形式の切り替え（部品設計『表示形式の切り替え.tsx』）。形式ごとに同じ幅のボタンを 1 つのブロックの中につなげて並べ、選んでいる形式を浮き出た確認した目にする
import type { IconName } from "@/shared/components/icon";
import { SegmentedButtons } from "@/shared/components/segmented-buttons";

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
  <SegmentedButtons
    label="表示形式"
    items={views.map(({ key, label }) => ({ value: key, label, icon: VIEW_ICON[key] }))}
    value={current}
    onChange={(key) => {
      if (key !== current) onChange(key);
    }}
    className={classes.group}
  />
);
