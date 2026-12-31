// トップバーの状態のアイコンとセッションの情報へ指定する値を、セッションの状態と利用枠の応答から求める
import type { SessionStatusReply, SessionUsageReply } from "@/shared/api/generated/model";
import type { SessionActivity, SessionInfoData } from "@/shared/components/session-info";

/** 利用枠の query のキーの先頭。`["session"]` で始めると、セッションの状態の再取得のたびに取得し直すため、別の名前にする */
export const SESSION_USAGE_QUERY_KEY = ["session-usage"] as const;

/** 利用枠の取得の状態。取得中は `loading`、取得できなければ `null` */
export type SessionUsageState = SessionUsageReply | "loading" | null;

/** トップバーの引数 `session` の値 */
export type TopbarSession = { activity: SessionActivity; info: SessionInfoData; now: Date; onOpenChange: (open: boolean) => void };

/** 応答から、アイコンの状態と情報の中身を組み立てる。`offline` の間は、状態を `unknown` にする */
export const toSessionInfo = (_values: { response: SessionStatusReply; usage: SessionUsageState; offline: boolean }): { activity: SessionActivity; info: SessionInfoData } => {
  throw new Error("未実装");
};

/** 使用中のアカウントの名前。claude-balancer を経由していなければ、設定のフォルダの名前にする */
export const accountNameOf = (_response: Pick<SessionStatusReply, "account" | "balancer_account">): string | null => {
  throw new Error("未実装");
};

/** トップバーへ指定する値を返却する。最初の応答が届くまでと、配る書き出しでは `undefined`。利用枠は、情報を開いている間のみ取得する */
export const useSessionInfo = (_options: { offline: boolean }): TopbarSession | undefined => {
  throw new Error("未実装");
};
