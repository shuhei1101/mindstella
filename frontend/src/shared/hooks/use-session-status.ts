// 画面の MindStella のセッションの状態の query と、画面からの再起動・ワークスペースの再オープンの mutation をまとめ、状態のバーへ指定する状態を返却する
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { getGetSessionQueryOptions, postReopen, postSessionRestart } from "@/shared/api/generated/preview";
import type { SessionStatusReply } from "@/shared/api/generated/model";
import type { SessionStatus, WaitingItem } from "@/shared/components/session-status-banner";
import { AppError } from "@/shared/core/app-error";
import { isEmbedded } from "@/shared/core/embedded";

/** 書き換えの通知の `session` とまとめて送信の成功が再読み込みする query のキー */
export const SESSION_QUERY_KEY = ["session"] as const;

/** 記録が無い警告の値（インターフェース定義『画面の MindStella のセッションの状態』の `warnings`） */
const LAUNCH_RECORD_MISSING = "launch_record_missing";

/** 開き直しの失敗が理由を持たないときに出す文言 */
const REOPEN_FAILED = "開き直せませんでした";

/** 再起動の途中で断られた 409（`stage: restarting`）か。ほかの段階の 409 と失敗は理由を出す */
const isRestartingConflict = (error: AppError): boolean =>
  error.statusCode === 409 && typeof error.body === "object" && error.body !== null && (error.body as { stage?: unknown }).stage === "restarting";

/** 待っている作業を、バックグラウンドタスク・予約の順に並べる。予約の名前は、予約したプロンプトにする */
const waitingItemsOf = (response: SessionStatusReply): WaitingItem[] => [
  ...response.background_tasks.map(({ id, name, started_at }): WaitingItem => ({ kind: "task", id, name, startedAt: started_at })),
  ...response.session_crons.map(({ id, prompt, next_at, schedule }): WaitingItem => ({ kind: "cron", id, name: prompt, nextAt: next_at, schedule })),
];

/** 応答から状態のバーの状態を組み立てる（部品設計『トップバー.tsx』の `sessionStatus` の対応） */
export const toSessionStatus = ({ response, retrying, warningClosed, reopening, reopenError }: { response: SessionStatusReply; retrying: boolean; warningClosed: boolean; reopening: boolean; reopenError: string | null }): SessionStatus => {
  if (response.closed) return { kind: "closed", reopening, error: reopenError };
  if (response.status === "restarting") return { kind: "restarting", waiting: response.waiting };
  // 落ちていて理由がある: 再起動の失敗として出す（理由が無いときは次の送信で再起動するので出さない）
  if (response.status !== "running" && response.status !== "none" && response.last_error !== null) {
    return { kind: "failed", reason: response.last_error, retrying };
  }
  // 止まった理由を特定できない: Discord へ通知しないため、ほかの警告より先に出す
  if (response.unidentified) return { kind: "unknown" };
  if (response.warnings.includes(LAUNCH_RECORD_MISSING) && !warningClosed) return { kind: "launch_record_missing" };
  const items = waitingItemsOf(response);
  return items.length === 0 ? { kind: "running" } : { kind: "waiting", items };
};

/** 状態のバーへ指定する状態と、再起動・開き直し・警告を閉じる操作を返却する。配る書き出しでは取得せず running を返却する */
export const useSessionStatus = (): { status: SessionStatus; restart: () => void; reopen: () => void; closeWarning: () => void } => {
  const queryClient = useQueryClient();
  const embedded = isEmbedded();
  const query = useQuery({
    ...getGetSessionQueryOptions(),
    queryKey: SESSION_QUERY_KEY,
    enabled: !embedded,
    select: (response) => (response.status === 200 ? response.data : null),
  });
  const restart = useMutation({
    mutationFn: () => postSessionRestart(),
    // 受け付けた後も、再起動の途中で断られた後も、今の状態を再取得する
    onSettled: () => queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY }),
  });
  const reopen = useMutation({
    mutationFn: () => postReopen(),
    // 開き直した後に今の状態を再取得する（失敗は理由を出して押せるままにする）
    onSuccess: () => queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY }),
  });
  // 次に開き直しを呼ぶと mutation の失敗は消える
  const reopenError = reopen.error === null ? null : reopen.error instanceof AppError && reopen.error.message !== "" ? reopen.error.message : REOPEN_FAILED;
  // 記録が無い警告を閉じた（再起動の途中になったら戻し、再起動の後の警告は再び出す）
  const [warningClosed, setWarningClosed] = useState(false);
  const data = query.data ?? null;
  if (warningClosed && data?.status === "restarting") setWarningClosed(false);
  const base: SessionStatus = data === null ? { kind: "running" } : toSessionStatus({ response: data, retrying: restart.isPending, warningClosed, reopening: reopen.isPending, reopenError });
  // 再起動の依頼が再起動の途中以外の理由で断られた: その理由を出し、「再起動」を押せるままにする
  const refused = restart.error instanceof AppError && !isRestartingConflict(restart.error) ? restart.error.message : null;
  const status: SessionStatus = base.kind === "failed" && refused !== null ? { ...base, reason: refused } : base;
  return {
    status,
    restart: () => {
      restart.mutate();
    },
    reopen: () => {
      reopen.mutate();
    },
    closeWarning: () => {
      setWarningClosed(true);
    },
  };
};
