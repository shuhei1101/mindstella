// 設定の画面の「MindStella のセッション」の区画。使用中のアカウントを出し、切り替え先のアカウントと会話の引き継ぎを選んで再起動を依頼する。アカウントを変えずに新規の会話で再起動も依頼する
import { Button, Input } from "@mantine/core";
import { useId, useState } from "react";

import { useConfirmDialog } from "@/shared/components/confirm-dialog";
import { Icon } from "@/shared/components/icon";
import fieldStyles from "@/shared/styles/field.module.css";

import classes from "./session-account-field.module.css";

/** 再起動の依頼の中身。`account` が null なら今のアカウントの指定のまま */
export type AccountRestartRequest = { account: string | null; resume: boolean };

type SessionAccountFieldProps = {
  /** 使用中のアカウント（Claude Code の設定のフォルダ）。MindStella のセッションが無ければ null */
  account: string | null;
  /** 使用中のアカウントを指定して起動したか（偽なら claude-balancer が選んだアカウント） */
  specified: boolean;
  /** 再起動を依頼してから起動中に戻るまでの間 */
  restarting: boolean;
  /** 再起動の依頼が断られた理由（アカウントが見つからない 等） */
  error: string | null;
  /** 切り替え先のアカウントを借りられず、前のアカウントで起動し直したときの理由。無ければ null */
  switchFailure: string | null;
  /** 再起動を依頼する。受け付けられたら onAccepted を呼ぶ */
  onRestart: (input: { request: AccountRestartRequest; onAccepted: () => void }) => void;
  /** 断られた理由を消す */
  onClearError: () => void;
};

/** 会話の引き継ぎの選択肢。既定は新規の会話 */
const CONVERSATION_CHOICES = [
  { value: "new", label: "新規の会話で始める" },
  { value: "resume", label: "前の会話を引き継ぐ" },
] as const;

type ConversationChoice = (typeof CONVERSATION_CHOICES)[number]["value"];

/** 切り替え先のアカウントの入力の上限の文字数 */
const ACCOUNT_MAX_LENGTH = 1024;

/** 切り替え先のアカウントと会話の引き継ぎを選んで再起動を依頼するフォーム */
const SwitchForm = ({ restarting, error, onClearError, onSubmit, onCancel }: Pick<SessionAccountFieldProps, "restarting" | "error" | "onClearError"> & { onSubmit: (request: AccountRestartRequest) => void; onCancel: () => void }) => {
  const [target, setTarget] = useState("");
  const empty = target.trim() === "";
  const [conversation, setConversation] = useState<ConversationChoice>("new");
  const inputId = useId();
  const errorId = useId();
  const choiceLabel = useId();
  return (
    <div className={classes.box}>
      <div className={classes.box2}>
        <Input.Label htmlFor={inputId} required>
          切り替え先のアカウント
        </Input.Label>
        <input className={fieldStyles.field}
          id={inputId}
          type="text"
          required
          value={target}
          maxLength={ACCOUNT_MAX_LENGTH}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={error === null ? undefined : true}
          aria-describedby={error === null ? `${inputId}-hint` : errorId}
          onChange={(event) => {
            setTarget(event.target.value);
            if (error !== null) onClearError();
          }}
        />
        {error === null ? (
          <p id={`${inputId}-hint`} className={classes.text}>Claude Code の設定のフォルダを、~ から始まるパスか絶対パスで入力します。</p>
        ) : (
          <p id={errorId} role="alert" className={classes.text2}>
            <Icon name="alert" className={classes.icon} />
            <span className={classes.label2}>{error}</span>
          </p>
        )}
      </div>
      <div role="radiogroup" aria-labelledby={choiceLabel} className={classes.box3}>
        <span id={choiceLabel} className={classes.label}>
          会話
        </span>
        {CONVERSATION_CHOICES.map((choice) => (
          <label key={choice.value} className={classes.label3}>
            <input type="radio" name={`${choiceLabel}-conversation`} value={choice.value} checked={conversation === choice.value} className={classes.input} onChange={() => { setConversation(choice.value); }} />
            {choice.label}
          </label>
        ))}
        <p className={classes.text}>
          {conversation === "new" ? "会話の履歴は引き継ぎません。話し合いの記録とスレッドは、再起動した後も参照できます。" : "前のアカウントの会話の続きから再開します。"}
        </p>
      </div>
      <div className={classes.box4}>
        <Button
          disabled={restarting}
          className={classes.restart}
          aria-disabled={empty ? true : undefined}
          title={empty ? "切り替え先のアカウントを入力してください" : undefined}
          onClick={() => {
            if (!empty) onSubmit({ account: target.trim(), resume: conversation === "resume" });
          }}
        >
          {restarting ? <Icon name="spin" className={classes.icon2} /> : <Icon name="refresh" />}
          {restarting ? "再起動中" : "再起動"}
        </Button>
        <Button variant="default" disabled={restarting} onClick={onCancel}>
          <Icon name="x" />
          キャンセル
        </Button>
      </div>
    </div>
  );
};

/** 再起動を押したボタン。状態のバーから依頼した再起動は、アカウント切り替えのボタンに出す */
type RestartTrigger = "switch" | "new_conversation";

/** 新規の会話で再起動する前の確認 */
const NEW_CONVERSATION_CONFIRM = {
  title: "新規の会話で再起動しますか",
  description: "前の会話の履歴は引き継ぎません。話し合いの記録とスレッドは、再起動した後も参照できます。",
  confirmText: "新規の会話で再起動",
};

type SessionActionsProps = {
  disabled: boolean;
  restarting: boolean;
  trigger: RestartTrigger;
  error: string | null;
  onSwitch: () => void;
  onNewConversation: () => void;
};

/** アカウント切り替えと新規の会話での再起動のボタンと、断られた理由 */
const SessionActions = ({ disabled, restarting, trigger, error, onSwitch, onNewConversation }: SessionActionsProps) => {
  const switching = restarting && trigger === "switch";
  const renewing = restarting && trigger === "new_conversation";
  return (
    <div className={classes.box2}>
      <div className={classes.box4}>
        <Button variant="default" disabled={disabled} onClick={onSwitch}>
          {switching ? <Icon name="spin" className={classes.icon2} /> : <Icon name="updown" />}
          {switching ? "再起動中" : "アカウント切り替え"}
        </Button>
        {/* 待つ間もボタンの幅を変えないよう、文言は変えずにアイコンだけを回す表示にする */}
        <Button variant="default" disabled={disabled} aria-busy={renewing} onClick={onNewConversation}>
          {renewing ? <Icon name="spin" className={classes.icon2} /> : <Icon name="refresh" />}
          新規の会話で再起動
        </Button>
      </div>
      {error === null ? null : (
        <p role="alert" className={classes.text2}>
          <Icon name="alert" className={classes.icon} />
          <span className={classes.label2}>{error}</span>
        </p>
      )}
    </div>
  );
};

export const SessionAccountField = ({ account, specified, restarting, error, switchFailure, onRestart, onClearError }: SessionAccountFieldProps) => {
  const confirm = useConfirmDialog();
  const [open, setOpen] = useState(false);
  const [trigger, setTrigger] = useState<RestartTrigger>("switch");
  const [wasRestarting, setWasRestarting] = useState(restarting);
  // 再起動が終わったら、次の再起動（状態のバーからの依頼を含む）をアカウント切り替えのボタンに出す
  if (restarting !== wasRestarting) {
    setWasRestarting(restarting);
    if (!restarting) setTrigger("switch");
  }
  const close = () => {
    setOpen(false);
    onClearError();
  };
  const restartWithNewConversation = async () => {
    onClearError();
    if (!(await confirm(NEW_CONVERSATION_CONFIRM))) return;
    setTrigger("new_conversation");
    onRestart({ request: { account: null, resume: false }, onAccepted: () => undefined });
  };
  const unavailable = account === null || restarting;
  return (
    <div className={classes.box}>
      <div className={classes.box2}>
        <span className={classes.label}>使用中のアカウント</span>
        <div className={classes.box5}>
          <code className={classes.code}>{account ?? "なし"}</code>
          {account === null ? null : <span className={classes.label4}>{specified ? "指定したアカウント" : "claude-balancer が選んだアカウント"}</span>}
        </div>
      </div>
      {switchFailure === null ? null : (
        <div role="alert" className={classes.box6}>
          <Icon name="alert" className={classes.icon3} />
          <div className={classes.box7}>
            <span>切り替え先のアカウントを借りられなかったため、前のアカウントで起動しました。</span>
            <span className={classes.label5}>{switchFailure}</span>
          </div>
        </div>
      )}
      {open ? (
        <SwitchForm restarting={restarting} error={error} onClearError={onClearError} onSubmit={(request) => { onRestart({ request, onAccepted: close }); }} onCancel={close} />
      ) : (
        <SessionActions
          disabled={unavailable}
          restarting={restarting}
          trigger={trigger}
          error={error}
          onSwitch={() => {
            onClearError();
            setTrigger("switch");
            setOpen(true);
          }}
          onNewConversation={() => { void restartWithNewConversation(); }}
        />
      )}
    </div>
  );
};
