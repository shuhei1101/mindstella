// 選んだ箇所へのコメントの範囲。差分の表示・配る書き出しの外で、描いた本文・値を mdmark の `<mdmark-comments>` で包み、その箇所に付いたコメントのマーカーと吹き出しを描かせる
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { useLibrary } from "@/shared/adapters/libraries";
import { COMMENT_MATCH_IGNORE, SEARCH_SELECTION_ACTION } from "@/shared/adapters/mdmark-elements";
import { mdmarkCommentsOf, type ReviewItem, type Thread } from "@/shared/core/comments";
import { commentsQuery, threadsQuery } from "@/shared/hooks/preview-queries";

export type CommentScopeProps = {
  /** 開いている項目の ID */
  id: string;
  /** 値のキーのパス。本文は null */
  valueKey: string | null;
  children: ReactNode;
};

const NO_ITEMS: readonly ReviewItem[] = [];
const NO_THREADS: readonly Thread[] = [];
const SELECTION_ACTIONS = [SEARCH_SELECTION_ACTION];

export const CommentScope = ({ id, valueKey, children }: CommentScopeProps) => {
  const { status } = useLibrary("mdmark");
  const comments = useQuery(commentsQuery());
  // スレッドは外枠が読み込む。ここでは読み込みを作成せず、読み込んだ分を使用する
  const threads = useQuery({ ...threadsQuery(), enabled: false });
  if (status !== "ready") return <>{children}</>;
  const items = comments.data?.status === 200 ? ((comments.data.data as { items?: ReviewItem[] }).items ?? NO_ITEMS) : NO_ITEMS;
  const posted = threads.data?.status === 200 ? ((threads.data.data as { threads?: Thread[] }).threads ?? NO_THREADS) : NO_THREADS;
  return (
    <mdmark-comments comments={mdmarkCommentsOf({ id, key: valueKey, items, threads: posted })} externalForm matchIgnore={COMMENT_MATCH_IGNORE} selectionActions={SELECTION_ACTIONS}>
      {children}
    </mdmark-comments>
  );
};
