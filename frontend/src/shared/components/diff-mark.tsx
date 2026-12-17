// 差分のマーカー（部品設計『差分のマーカー.tsx』）。色だけでなく構造（+ と ● と −）でも新規と変更と削除したを分け、名前は読み上げに残す
import { VisuallyHidden } from "@mantine/core";

import { Icon, type IconName } from "@/shared/components/icon";

import classes from "./diff-mark.module.css";

/** 差分のマーカーの種類 */
type DiffKind = "new" | "changed" | "removed";

/** 項目の ID → 差分のマーカー（削除した項目は中身が残らないので、マーカーは新規と変更だけ） */
export type DiffMarks = Record<string, Exclude<DiffKind, "removed">>;

const DIFF_LABEL: Record<DiffKind, string> = { new: "新規", changed: "変更", removed: "削除した" };
const DIFF_GLYPH: Record<DiffKind, IconName> = { new: "plus", changed: "changed", removed: "minus" };

type DiffMarkProps = { kind: DiffKind; labeled?: boolean };

export const DiffMark = ({ kind, labeled = false }: DiffMarkProps) =>
  labeled ? (
    <span data-kind={kind} className={classes.badge}>
      <Icon name={DIFF_GLYPH[kind]} className={classes.icon} />
      {DIFF_LABEL[kind]}
    </span>
  ) : (
    <span title={DIFF_LABEL[kind]} data-kind={kind} className={classes.mark}>
      <Icon name={DIFF_GLYPH[kind]} className={classes.icon} />
      <VisuallyHidden>{DIFF_LABEL[kind]}</VisuallyHidden>
    </span>
  );
