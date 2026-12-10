// SPA が読み込む query（記録・レビュー中のコメント・保存待ちの編集・スレッド）と再読み込みし
import { queryOptions, type QueryClient } from "@tanstack/react-query";

import {
  getGetCommentsQueryOptions,
  getGetEditsQueryOptions,
  getGetLocalRuleQueryOptions,
  getGetRecordsQueryOptions,
  getGetThreadsQueryOptions,
} from "@/shared/api/generated/preview";
import { loadIncludes } from "@/shared/core/includes";

/** 記録の query */
export const recordsQuery = () => getGetRecordsQueryOptions();

/** レビュー中のコメントの query */
export const commentsQuery = () => getGetCommentsQueryOptions();

/** 保存待ちの編集の query */
export const editsQuery = () => getGetEditsQueryOptions();

/** スレッドの query */
export const threadsQuery = () => getGetThreadsQueryOptions();

/** ワークスペースの直下の CLAUDE.md（ローカルルール）の query。ペインを開いたときだけ取得する */
export const localRuleQuery = () => getGetLocalRuleQueryOptions();

/** 取り込み先の query の queryKey の頭（書き換えの通知でまとめて再読み込みする） */
const INCLUDES_QUERY_KEY = ["includes"] as const;

/** 資料の本文の取り込み先の本文（`loadIncludes` の結果）の query */
export const includesQuery = ({ markdown, docPath, load }: { markdown: string; docPath: string; load: (path: string) => Promise<string | null> }) =>
  queryOptions({
    queryKey: [...INCLUDES_QUERY_KEY, docPath, markdown] as const,
    queryFn: () => loadIncludes({ markdown, docPath, load }),
  });

/** ルートの loader で先読みする query */
export const previewQueries = () => [recordsQuery(), commentsQuery(), editsQuery(), threadsQuery()] as const;

/** 書き換えの通知と編集の後に 4 つの query とローカルルールと取り込み先を再読み込みする */
export const invalidatePreview = async (queryClient: QueryClient): Promise<void> => {
  await Promise.all([
    ...[...previewQueries(), localRuleQuery()].map((query) => queryClient.invalidateQueries({ queryKey: query.queryKey })),
    // 本文が変わらず取り込み先のファイルだけが書き換わったときも取り直す
    queryClient.invalidateQueries({ queryKey: INCLUDES_QUERY_KEY }),
  ]);
};
