// 本文の差分の見せ方の切り替え（部品設計『本文の差分の見せ方の切り替え.tsx』）
import { SegmentedButtons } from "@/shared/components/segmented-buttons";

import classes from "./body-diff-view-switch.module.css";

/** 本文の差分の見せ方（`rendered` は描いた結果、`source` は原文の差分） */
export type BodyDiffView = "rendered" | "source";

const BODY_DIFF_VIEWS = [
  { value: "rendered", label: "描いた結果" },
  { value: "source", label: "原文の差分" },
] as const satisfies readonly { value: BodyDiffView; label: string }[];

type BodyDiffViewSwitchProps = { view: BodyDiffView; onChange: (view: BodyDiffView) => void };

/** 押している方を押したときも通知する（mdmark の「変更表示」で閉じた行の差分を開き直す） */
export const BodyDiffViewSwitch = ({ view, onChange }: BodyDiffViewSwitchProps) => (
  <SegmentedButtons label="本文の差分の見せ方" items={BODY_DIFF_VIEWS} value={view} onChange={onChange} variant="outline" className={classes.group} />
);
