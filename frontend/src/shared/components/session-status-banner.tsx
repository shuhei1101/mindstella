// MindStella のセッションの状態のバー。トップバーの下に、再起動の途中・再起動の失敗と理由・追加の MCP とプラグインの記録が無いことの警告・ワークスペースのクローズと開き直しのボタンを出す。自動では閉じない
import { ActionIcon, Button } from "@mantine/core";
import type { ReactNode } from "react";

import { BandFold } from "@/shared/components/band-fold";
import { Icon } from "@/shared/components/icon";

import classes from "./session-status-banner.module.css";

/** バーに出す状態。`failed` の `retrying` は再起動を依頼してから起動中に戻るまでの間。`closed` の `reopening` は開き直しを依頼してから応答までの間、`error` は前回の開き直しに失敗した理由 */
export type SessionStatus =
  | { kind: "running" }
  | { kind: "restarting"; waiting: number }
  | { kind: "failed"; reason: string; retrying: boolean }
  | { kind: "launch_record_missing" }
  | { kind: "closed"; reopening: boolean; error: string | null };

type SessionStatusBannerProps = {
  status: SessionStatus;
  onRestart?: () => void;
  onReopen?: () => void;
  onClose?: () => void;
};

/** バーの本文の見出しと文 */
const Body = ({ title, children }: { title: string; children: ReactNode }) => (
  <BandFold>
    {/* eslint-disable-next-line no-restricted-syntax -- 見出しは部品が持つ固定の文言で、記録の文字ではない */}
    <strong className={classes.heading}>{title}</strong>
    {children}
  </BandFold>
);

/** ワークスペースのクローズと、開き直しのボタン・開き直しに失敗した理由 */
const ClosedBar = ({ status, onReopen }: { status: Extract<SessionStatus, { kind: "closed" }>; onReopen: (() => void) | undefined }) => {
  const failed = status.error !== null;
  return (
    <div role={failed ? "alert" : "status"} className={classes.bar}>
      <Icon name={failed ? "alert" : "lock"} className={failed ? classes.alertIcon : classes.lockIcon} />
      {failed ? (
        <Body title="開き直せませんでした">
          {status.error}
          <span className={classes.note}>ワークスペースはクローズしたままです。</span>
        </Body>
      ) : (
        <Body title="クローズしています">送信したコメントはスレッドに残ります。開き直した後にコメントを送信すると、MindStella のセッションが起動して取り込みます。</Body>
      )}
      <Button variant="default" className={classes.button} disabled={status.reopening} onClick={onReopen}>
        {status.reopening ? <Icon name="spin" className={classes.spin} /> : null}
        {status.reopening ? "開き直し中" : "開き直す"}
      </Button>
    </div>
  );
};

export const SessionStatusBanner = ({ status, onRestart, onReopen, onClose }: SessionStatusBannerProps) => {
  switch (status.kind) {
    case "running":
      return null;
    case "restarting":
      return (
        <div role="status" className={classes.bar}>
          <Icon name="spin" className={classes.progressIcon} />
          <Body title="MindStella のセッションを再起動しています">
            {status.waiting === 0 ? "送信したコメントは、準備ができてから入力します。" : `送信したコメント ${String(status.waiting)} 件は、準備ができてから入力します。`}
          </Body>
        </div>
      );
    case "failed":
      return (
        <div role="alert" className={classes.bar}>
          <Icon name="alert" className={classes.alertIcon} />
          <Body title="MindStella のセッションを再起動できませんでした">
            {status.reason}
            <span className={classes.note}>送信したコメントは保存されていて、再起動した後に入力します。</span>
          </Body>
          <Button variant="default" className={classes.button} disabled={status.retrying} onClick={onRestart}>
            {status.retrying ? <Icon name="spin" className={classes.spin} /> : null}
            {status.retrying ? "再起動中" : "再起動"}
          </Button>
        </div>
      );
    case "launch_record_missing":
      return (
        <div role="alert" data-closable className={classes.bar}>
          <Icon name="alert" className={classes.alertIcon} />
          <Body title="追加の MCP とプラグインの記録がありません">
            記録が無いため、追加の MCP とプラグインを付けずに MindStella のセッションを起動しました。コメントは送信できます。追加の MCP とプラグインが要るときは、起動したアプリから再起動してください。
          </Body>
          <ActionIcon variant="subtle" className={classes.close} aria-label="警告を閉じる" data-tooltip="警告を閉じる" onClick={onClose}>
            <Icon name="x" />
          </ActionIcon>
        </div>
      );
    case "closed":
      return <ClosedBar status={status} onReopen={onReopen} />;
    default: {
      const unknown: never = status;
      return unknown;
    }
  }
};
