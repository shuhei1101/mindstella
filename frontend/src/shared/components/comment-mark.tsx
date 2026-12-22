// コメントのマーカー（部品設計『コメントのマーカー.tsx』）。数字は画面にだけ見せ、読み上げは実数の「コメント {件数} 件」を持つ
import { OutlineBadge } from "@/shared/components/outline-badge";

import classes from "./comment-mark.module.css";

const COMMENT_MARK_SHOWN_MAX = 99;

type CommentMarkProps = { count: number };

export const CommentMark = ({ count }: CommentMarkProps) => (
  <OutlineBadge label={`コメント ${String(count)} 件`} text={count > COMMENT_MARK_SHOWN_MAX ? `${String(COMMENT_MARK_SHOWN_MAX)}+` : String(count)} icon="bubble" shape="pill" className={classes.mark} />
);
