// 差分のマーカー（部品設計『差分のマーカー.tsx』）。色だけでなく構造（+ と ● と −）でも新規と変更と削除したを分け、名前は読み上げに残す
import type { IconName } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";

import classes from "./diff-mark.module.css";

/** 差分のマーカーの種類 */
type DiffKind = "new" | "changed" | "removed";

/** 項目の ID → 差分のマーカー（削除した項目は中身が残らないので、マーカーは新規と変更だけ） */
export type DiffMarks = Record<string, Exclude<DiffKind, "removed">>;

const DIFF_LABEL: Record<DiffKind, string> = { new: "新規", changed: "変更", removed: "削除した" };
const DIFF_GLYPH: Record<DiffKind, IconName> = { new: "plus", changed: "changed", removed: "minus" };

type DiffMarkProps = { kind: DiffKind; labeled?: boolean };

export const DiffMark = ({ kind, labeled = false }: DiffMarkProps) => (
  <OutlineBadge label={DIFF_LABEL[kind]} icon={DIFF_GLYPH[kind]} iconOnly={!labeled} shape={labeled ? "square" : "plain"} className={classes.mark} dataAttributes={{ "data-kind": kind }} />
);
