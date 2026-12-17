// コメントのマーカー（部品設計『コメントのマーカー.tsx』）。数字は画面にだけ見せ、読み上げは実数の「コメント {件数} 件」を持つ
import { VisuallyHidden } from "@mantine/core";

import { Icon } from "@/shared/components/icon";

import classes from "./comment-mark.module.css";

const COMMENT_MARK_SHOWN_MAX = 99;

type CommentMarkProps = { count: number };

export const CommentMark = ({ count }: CommentMarkProps) => {
  const spoken = `コメント ${String(count)} 件`;
  return (
    <span title={spoken} className={classes.mark}>
      <Icon name="bubble" className={classes.icon} />
      <span aria-hidden="true">{count > COMMENT_MARK_SHOWN_MAX ? `${String(COMMENT_MARK_SHOWN_MAX)}+` : String(count)}</span>
      <VisuallyHidden>{spoken}</VisuallyHidden>
    </span>
  );
};
