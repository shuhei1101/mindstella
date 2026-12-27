// コメントの一覧・スレッド・レビュー中の書き込みの画面が読み込む値（レビュー中の書き込み・下書き・スレッド・項目のタイトル・まとまりの説明）
import { useQuery } from "@tanstack/react-query";
import { useCallback } from "react";

import { AppError } from "@/shared/core/app-error";
import type { Draft, ReviewItem, Thread } from "@/shared/core/comments";
import type { LookupTitle } from "@/shared/core/post-links";
import type { RecordIndex } from "@/shared/core/records";
import { commentsQuery, threadsQuery } from "@/shared/hooks/preview-queries";
import { useTargetNames } from "@/shared/hooks/use-claude-md";
import { useRecords } from "@/shared/hooks/use-records";

const NO_ITEMS: readonly ReviewItem[] = [];
const NO_DRAFTS: readonly Draft[] = [];
const NO_THREADS: readonly Thread[] = [];

export type CommentData = {
  items: readonly ReviewItem[];
  drafts: readonly Draft[];
  threads: readonly Thread[];
  /** スレッドを読み込めたか */
  threadsLoaded: boolean;
  /** スレッドを読み込めなかった理由（届かなければ `detail` が null）。読み込めていれば null */
  threadsError: { detail: string | null } | null;
  titles: LookupTitle;
  /** 書き込みの向け先の名前（CLAUDE.md は実際のファイル名、項目は ID） */
  nameOf: (target: string) => string;
  /** 向け先の CLAUDE.md の直上のフォルダの名前。ほかの向け先は null */
  folderOf: (target: string) => string | null;
  /** 向け先を開けるか（適用されている一覧に無い CLAUDE.md は開けない） */
  canOpen: (target: string) => boolean;
  changeSets: LookupTitle;
  /** 記録の索引（本文の項目の ID のツールチップ）。読み込めていなければ null */
  index: RecordIndex | null;
};

export const useCommentData = (): CommentData => {
  const comments = useQuery(commentsQuery());
  const threadsResult = useQuery(threadsQuery());
  const { index } = useRecords();
  const body = comments.data?.status === 200 ? (comments.data.data as { items?: ReviewItem[]; drafts?: Draft[] }) : undefined;
  const threads = threadsResult.data?.status === 200 ? (threadsResult.data.data.threads as unknown as Thread[]) : undefined;
  const error = threadsResult.error;
  const { nameOf, folderOf, canOpen } = useTargetNames();
  // CLAUDE.md は直上のフォルダを題名にし、同じ名前のファイルを見分けられるようにする
  const titles: LookupTitle = (id) => index?.byId.get(id)?.item.title ?? folderOf(id);
  const changeSets = useCallback<LookupTitle>((id) => index?.data.changes.sets.find((set) => set.id === id)?.summary ?? null, [index]);
  return {
    items: body?.items ?? NO_ITEMS,
    drafts: body?.drafts ?? NO_DRAFTS,
    threads: threads ?? NO_THREADS,
    threadsLoaded: threads !== undefined,
    threadsError: error === null ? null : { detail: error instanceof AppError ? error.message : null },
    titles,
    nameOf,
    folderOf,
    canOpen,
    changeSets,
    index: index ?? null,
  };
};
