// コメントのマーカー（部品設計『コメントのマーカー.tsx』）。数字は画面にだけ見せ、読み上げは実数の「コメント {件数} 件」を持つ
import { Icon } from "@/shared/components/icon";

const COMMENT_MARK_SHOWN_MAX = 99;

export type CommentMarkProps = { count: number };

export const CommentMark = ({ count }: CommentMarkProps) => {
  const spoken = `コメント ${String(count)} 件`;
  return (
    <span title={spoken} className="inline-flex h-4.5 items-center gap-0.5 rounded-full border border-mark-line bg-mark-weak px-1.5 text-xs text-foreground">
      <Icon name="bubble" className="size-3" />
      <span aria-hidden="true">{count > COMMENT_MARK_SHOWN_MAX ? `${String(COMMENT_MARK_SHOWN_MAX)}+` : String(count)}</span>
      <span className="sr-only">{spoken}</span>
    </span>
  );
};
