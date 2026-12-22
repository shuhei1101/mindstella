// スレッドの状態の札・レビュー中のマーカー・未読の札（スレッドの行・スレッド・レビュー中の書き込みの画面が使用する）
import type { IconName } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";
import type { Thread } from "@/shared/core/comments";

import classes from "./thread-state.module.css";

/** 作成者の呼び名 */
export const AUTHOR_LABELS = { user: "あなた", ai: "AI" } as const;

/** 状態の札の種類（レビュー中は、まだ送信していない新規スレッド） */
export type ThreadStateKind = Thread["status"] | "pending";

/** 状態の札のマーカーと文言 */
export const STATE_LABELS = {
  open: { icon: "changed", label: "オープン" },
  closed: { icon: "check", label: "クローズ" },
  pending: { icon: "edit", label: "レビュー中" },
} as const satisfies Record<ThreadStateKind, { icon: IconName; label: string }>;

/** 状態の札（色に加えてマーカーと文字で区別する） */
export const ThreadState = ({ status }: { status: ThreadStateKind }) => (
  <OutlineBadge label={STATE_LABELS[status].label} icon={STATE_LABELS[status].icon} className={classes.state} dataAttributes={{ "data-state": status }} />
);

/** レビュー中のマーカー */
export const PendingMark = () => <OutlineBadge label="レビュー中" icon="edit" className={classes.pending} dataAttributes={{ "data-part": "pending" }} />;

/** 保持中のマーカー */
export const KeepMark = () => <OutlineBadge label="保持中" icon="keep" shape="plain" className={classes.keep} dataAttributes={{ "data-part": "keep" }} />;

/** 未読の札 */
export const UnseenMark = () => (
  <span data-part="unread" className={classes.unread}>
    <span aria-hidden="true" data-part="dot" className={classes.dot} />
    未読
  </span>
);
