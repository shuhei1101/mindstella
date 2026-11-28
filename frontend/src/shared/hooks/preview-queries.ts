// SPA が読み込む query（記録・レビュー中のコメント・保存待ちの編集・スレッド）と再読み込みし
import type { QueryClient } from "@tanstack/react-query";

import {
  getGetCommentsQueryOptions,
  getGetEditsQueryOptions,
  getGetRecordsQueryOptions,
  getGetThreadsQueryOptions,
} from "@/shared/api/generated/preview";

/** 記録の query */
export const recordsQuery = () => getGetRecordsQueryOptions();

/** レビュー中のコメントの query */
export const commentsQuery = () => getGetCommentsQueryOptions();

/** 保存待ちの編集の query */
export const editsQuery = () => getGetEditsQueryOptions();

/** スレッドの query */
export const threadsQuery = () => getGetThreadsQueryOptions();

/** ルートの loader で先読みする query */
export const previewQueries = () => [recordsQuery(), commentsQuery(), editsQuery(), threadsQuery()] as const;

/** 書き換えの通知と編集の後に 4 つの query を再読み込みする */
export const invalidatePreview = async (queryClient: QueryClient): Promise<void> => {
  await Promise.all(previewQueries().map((query) => queryClient.invalidateQueries({ queryKey: query.queryKey })));
};
