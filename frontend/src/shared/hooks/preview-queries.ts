// SPA が読み込む query（記録・レビュー中のコメント・保存待ちの編集・スレッド）と再読み込み
import { queryOptions, type QueryClient } from "@tanstack/react-query";

import {
  getGetCommentsQueryOptions,
  getGetEditsQueryOptions,
  getGetExternalDocCommitCheckQueryOptions,
  getGetRecordsQueryOptions,
  getGetThreadsQueryOptions,
} from "@/shared/api/generated/preview";
import { apiClient } from "@/shared/adapters/api-client";
import type { ClaudeMdFile } from "@/shared/core/claude-md";
import { loadIncludes } from "@/shared/core/includes";

/** 記録の query */
export const recordsQuery = () => getGetRecordsQueryOptions();

/** レビュー中のコメントの query */
export const commentsQuery = () => getGetCommentsQueryOptions();

/** 保存待ちの編集の query */
export const editsQuery = () => getGetEditsQueryOptions();

/** スレッドの query */
export const threadsQuery = () => getGetThreadsQueryOptions();

/** 適用される CLAUDE.md の query の queryKey の頭（書き換えの通知でまとめて再読み込みする） */
const CLAUDE_MD_QUERY_KEY = ["claude-md"] as const;

/** セッションに適用される CLAUDE.md の一覧の query */
export const claudeMdListQuery = () =>
  queryOptions({
    queryKey: [...CLAUDE_MD_QUERY_KEY, "list"] as const,
    queryFn: ({ signal }) => apiClient<{ data: { files: ClaudeMdFile[] }; status: 200 }>("/api/claude-md", { signal }),
  });

/** 選んだ CLAUDE.md の本文の query。ペインを開いたときだけ取得する */
export const claudeMdBodyQuery = (id: string) =>
  queryOptions({
    queryKey: [...CLAUDE_MD_QUERY_KEY, "body", id] as const,
    queryFn: ({ signal }) => apiClient<{ data: { content: string }; status: 200 }>(`/api/claude-md/${encodeURIComponent(id)}`, { signal }),
  });

/** 外部の資料の直コミットの可否の query の queryKey の頭（書き換えの通知でまとめて再読み込みする） */
const EXTERNAL_COMMIT_CHECK_QUERY_KEY = ["external-commit-check"] as const;

/** 外部の資料を AI が直コミットで修正できるかの query。外部の資料を開いたときだけ取得する */
export const externalCommitCheckQuery = (id: string) =>
  getGetExternalDocCommitCheckQueryOptions(id, { query: { queryKey: [...EXTERNAL_COMMIT_CHECK_QUERY_KEY, id] } });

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

/** 先読みする query の応答を全て待つ。失敗は画面が query の error で表示するため、無視する */
export const prefetchPreview = async (queryClient: QueryClient): Promise<void> => {
  const ignore = (): undefined => undefined;
  const [records, comments, edits, threads] = previewQueries();
  await Promise.all([
    queryClient.query(records).catch(ignore),
    queryClient.query(comments).catch(ignore),
    queryClient.query(edits).catch(ignore),
    queryClient.query(threads).catch(ignore),
  ]);
};

/** 書き換えの通知と編集の後に 4 つの query と適用される CLAUDE.md と取り込み先と直コミットの可否を再読み込みする */
export const invalidatePreview = async (queryClient: QueryClient): Promise<void> => {
  await Promise.all([
    ...previewQueries().map((query) => queryClient.invalidateQueries({ queryKey: query.queryKey })),
    queryClient.invalidateQueries({ queryKey: CLAUDE_MD_QUERY_KEY }),
    // 本文が変わらず取り込み先のファイルだけが書き換わったときも取り直す
    queryClient.invalidateQueries({ queryKey: INCLUDES_QUERY_KEY }),
    queryClient.invalidateQueries({ queryKey: EXTERNAL_COMMIT_CHECK_QUERY_KEY }),
  ]);
};
