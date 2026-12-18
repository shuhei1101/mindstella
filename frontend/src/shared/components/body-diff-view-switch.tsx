// 本文の差分の見せ方の切り替え（部品設計『本文の差分の見せ方の切り替え.tsx』）
import classes from "./body-diff-view-switch.module.css";

/** 本文の差分の見せ方（`rendered` は描いた結果、`source` は原文の差分） */
export type BodyDiffView = "rendered" | "source";

const BODY_DIFF_VIEW_BUTTON = { rendered: "描いた結果", source: "原文の差分" } as const satisfies Record<BodyDiffView, string>;

type BodyDiffViewSwitchProps = { view: BodyDiffView; onChange: (view: BodyDiffView) => void };

/** 押している方を押したときも通知する（mdmark の「変更表示」で閉じた行の差分を開き直す） */
export const BodyDiffViewSwitch = ({ view, onChange }: BodyDiffViewSwitchProps) => (
  <div role="group" aria-label="本文の差分の見せ方" className={classes.group}>
    {(["rendered", "source"] as const).map((value) => (
      <button
        key={value}
        type="button"
        data-view={value}
        aria-pressed={view === value}
        onClick={() => {
          onChange(value);
        }}
        className={classes.item}
      >
        {BODY_DIFF_VIEW_BUTTON[value]}
      </button>
    ))}
  </div>
);
