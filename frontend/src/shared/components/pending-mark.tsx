// 保存待ちのマーカー（部品設計『保存待ちのマーカー.tsx』）。差分のマーカー・コメントのマーカーと構造で見分けられるよう、破線のブロック（書き込めない編集は実線）にする
import type { IconName } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";
import type { PendingMarkKind } from "@/shared/core/edits";

import classes from "./pending-mark.module.css";

const PENDING_MARKS: Record<PendingMarkKind, { label: string; icon: IconName }> = {
  pending: { label: "保存待ち", icon: "layers" },
  remove: { label: "保存で削除", icon: "trash" },
  blocked: { label: "書き込めない", icon: "alert" },
};

type PendingMarkProps = { kind: PendingMarkKind; compact?: boolean };

export const PendingMark = ({ kind, compact = false }: PendingMarkProps) => {
  const { label, icon } = PENDING_MARKS[kind];
  return <OutlineBadge label={label} icon={icon} iconOnly={compact} className={classes.mark} dataAttributes={{ "data-kind": kind }} />;
};
