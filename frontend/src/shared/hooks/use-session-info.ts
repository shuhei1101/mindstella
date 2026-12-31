// トップバーの状態のアイコンとセッションの情報へ指定する値を、セッションの状態と利用枠の応答から求める
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { getGetSessionQueryOptions, getGetSessionUsageQueryOptions } from "@/shared/api/generated/preview";
import type { SessionStatusReply, SessionUsageReply, SessionUsageWindow } from "@/shared/api/generated/model";
import type { SessionActivity, SessionInfoData } from "@/shared/components/session-info";
import { isEmbedded } from "@/shared/core/embedded";
import { SESSION_QUERY_KEY } from "@/shared/hooks/use-session-status";

/** 利用枠の query のキーの先頭。`["session"]` で始めると、セッションの状態の再取得のたびに取得し直すため、別の名前にする。書き換えの通知の `open` は、両方を再取得する */
export const SESSION_USAGE_QUERY_KEY = ["session-usage"] as const;

/** 利用枠の取得の状態。取得中は `loading`、取得できなければ `null` */
export type SessionUsageState = SessionUsageReply | "loading" | null;

/** トップバーの引数 `session` の値 */
export type TopbarSession = { activity: SessionActivity; info: SessionInfoData; now: Date; onOpenChange: (open: boolean) => void };

/** 開いている間に、経過時間を求める今の時刻を進める間隔 */
const CLOCK_INTERVAL_MS = 60_000;

const usageWindowOf = (usageWindow: SessionUsageWindow | null) =>
  usageWindow === null ? null : { percent: Math.round(usageWindow.used_percentage), resetsAt: usageWindow.resets_at };

/** 応答から、アイコンの状態と情報の中身を組み立てる。`response` が `null`（一度も取得できていない）か、`unavailable`（通知の接続が切れているか、最後の取得に失敗した）の場合は、状態を `unknown` にし、全ての値を無しにする */
export const toSessionInfo = ({ response, usage, unavailable }: { response: SessionStatusReply | null; usage: SessionUsageState; unavailable: boolean }): { activity: SessionActivity; info: SessionInfoData } => {
  if (response === null || unavailable) {
    return { activity: "unknown", info: { context: null, usage: { fiveHour: null, weekly: null }, model: null, effort: null, account: null, work: null, tmux: null } };
  }
  const { activity, context, model, current_work: work, tmux } = response;
  return {
    activity,
    info: {
      context: context === null ? null : { percent: context.used_percentage, used: context.used_tokens, limit: context.max_tokens },
      usage: usage === "loading" ? usage : { fiveHour: usageWindowOf(usage?.five_hour ?? null), weekly: usageWindowOf(usage?.seven_day ?? null) },
      model: model?.name ?? null,
      effort: model?.effort ?? null,
      account: accountNameOf(response),
      work: work === null ? null : { startedAt: work.started_at },
      tmux: tmux === null ? null : { name: tmux.session, command: tmux.attach_command },
    },
  };
};

/** 使用中のアカウントの名前。claude-balancer を経由していなければ、設定のフォルダの名前にする */
export const accountNameOf = ({ account, balancer_account }: Pick<SessionStatusReply, "account" | "balancer_account">): string | null =>
  balancer_account ?? account?.split("/").filter((name) => name !== "").at(-1) ?? null;

/** トップバーへ指定する値を返却する。最初の取得の結果（応答か失敗）が出るまでと、配る書き出しでは `undefined`。`offline` は、書き換えの通知の接続が切れているか。利用枠は、情報を開いている間のみ取得する */
export const useSessionInfo = ({ offline }: { offline: boolean }): TopbarSession | undefined => {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [now, setNow] = useState(() => new Date());
  const session = useQuery({
    ...getGetSessionQueryOptions(),
    queryKey: SESSION_QUERY_KEY,
    enabled: !isEmbedded(),
    select: (response) => (response.status === 200 ? response.data : null),
  });
  const response = session.data ?? null;
  const usage = useQuery({
    ...getGetSessionUsageQueryOptions(),
    // アカウントか、動作中のセッションの有無が変わったら、前の利用枠を使用しない
    queryKey: [...SESSION_USAGE_QUERY_KEY, response === null ? null : accountNameOf(response), response?.activity === "stopped"],
    enabled: open && response !== null,
    // 開くたびに取得し直す
    staleTime: 0,
    select: (reply) => (reply.status === 200 ? reply.data : null),
  });
  useEffect(() => {
    if (!open) return;
    const timer = setInterval(() => { setNow(new Date()); }, CLOCK_INTERVAL_MS);
    return () => { clearInterval(timer); };
  }, [open]);
  // 失敗した後に取得し直す間は isPending に戻るため、応答か失敗が 1 回でも出たかで判定する
  if (!session.isFetched) return undefined;
  const usageState: SessionUsageState = usage.isError ? null : (usage.data ?? (usage.isPending ? "loading" : null));
  return {
    ...toSessionInfo({ response, usage: usageState, unavailable: offline || session.isError }),
    now,
    onOpenChange: (next) => {
      setOpen(next);
      if (!next) return;
      setNow(new Date());
      void queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
    },
  };
};
