// トップバーの状態のアイコンとセッションの情報へ指定する値を、セッションの状態と利用枠の応答から求める
import type { SessionStatusReply, SessionUsageReply } from "@/shared/api/generated/model";
import type { SessionActivity, SessionInfoData } from "@/shared/components/session-info";

/** 利用枠の query のキーの先頭。`["session"]` で始めると、セッションの状態の再取得のたびに取得し直すため、別の名前にする。書き換えの通知の `open` は、両方を再取得する */
export const SESSION_USAGE_QUERY_KEY = ["session-usage"] as const;

/** 利用枠の取得の状態。取得中は `loading`、取得できなければ `null` */
export type SessionUsageState = SessionUsageReply | "loading" | null;

/** トップバーの引数 `session` の値 */
export type TopbarSession = { activity: SessionActivity; info: SessionInfoData; now: Date; onOpenChange: (open: boolean) => void };

/** 応答から、アイコンの状態と情報の中身を組み立てる。`response` が `null`（一度も取得できていない）か、`unavailable`（通知の接続が切れているか、最後の取得に失敗した）の場合は、状態を `unknown` にし、全ての値を無しにする */
export const toSessionInfo = (_values: { response: SessionStatusReply | null; usage: SessionUsageState; unavailable: boolean }): { activity: SessionActivity; info: SessionInfoData } => {
  throw new Error("未実装");
};

/** 使用中のアカウントの名前。claude-balancer を経由していなければ、設定のフォルダの名前にする */
export const accountNameOf = (_response: Pick<SessionStatusReply, "account" | "balancer_account">): string | null => {
  throw new Error("未実装");
};

/** トップバーへ指定する値を返却する。最初の取得の結果（応答か失敗）が出るまでと、配る書き出しでは `undefined`。`offline` は、書き換えの通知の接続が切れているか。利用枠は、情報を開いている間のみ取得する */
export const useSessionInfo = (_options: { offline: boolean }): TopbarSession | undefined => {
  throw new Error("未実装");
};
