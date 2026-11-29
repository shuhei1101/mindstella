// 設定の画面の「MindStella のセッション」の区画。使用中のアカウントを出し、切り替え先のアカウントと会話の引き継ぎを選んで再起動を依頼する
import { useId, useState } from "react";

import { Icon } from "@/shared/components/icon";
import { Button } from "@/shared/components/ui/button";
import { Input } from "@/shared/components/ui/input";

/** 再起動の依頼の中身 */
export type AccountRestartRequest = { account: string; resume: boolean };

export type SessionAccountFieldProps = {
  /** 使用中のアカウント（Claude Code の設定のフォルダ）。MindStella のセッションが無ければ null */
  account: string | null;
  /** 使用中のアカウントを指定して起動したか（偽なら claude-balancer が選んだアカウント） */
  specified: boolean;
  /** 再起動を依頼してから起動中に戻るまでの間 */
  restarting: boolean;
  /** 再起動の依頼が断られた理由（アカウントが見つからない 等） */
  error: string | null;
  onRestart: (request: AccountRestartRequest) => void;
};

/** 会話の引き継ぎの選択肢。既定は新規の会話 */
const CONVERSATION_CHOICES = [
  { value: "new", label: "新規の会話で始める" },
  { value: "resume", label: "前の会話を引き継ぐ" },
] as const;

type ConversationChoice = (typeof CONVERSATION_CHOICES)[number]["value"];

/** 切り替え先のアカウントと会話の引き継ぎを選んで再起動を依頼するフォーム */
const SwitchForm = ({ restarting, error, onRestart, onCancel }: Pick<SessionAccountFieldProps, "restarting" | "error" | "onRestart"> & { onCancel: () => void }) => {
  const [target, setTarget] = useState("");
  const [conversation, setConversation] = useState<ConversationChoice>("new");
  const inputId = useId();
  const errorId = useId();
  const choiceLabel = useId();
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <label htmlFor={inputId} className="text-small font-medium">
          切り替え先のアカウント
        </label>
        <Input
          id={inputId}
          type="text"
          value={target}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={error === null ? undefined : true}
          aria-describedby={error === null ? `${inputId}-hint` : errorId}
          onChange={(event) => { setTarget(event.target.value); }}
        />
        {error === null ? (
          <p id={`${inputId}-hint`} className="m-0 text-xs text-muted-foreground">Claude Code の設定のフォルダを、~ から始まるパスか絶対パスで入力します。</p>
        ) : (
          <p id={errorId} role="alert" className="m-0 flex items-center gap-1 text-xs text-destructive">
            <Icon name="alert" className="size-4 flex-none" />
            <span className="min-w-0 wrap-anywhere">{error}</span>
          </p>
        )}
      </div>
      <div role="radiogroup" aria-labelledby={choiceLabel} className="flex flex-col gap-1.5">
        <span id={choiceLabel} className="text-small font-medium">
          会話
        </span>
        {CONVERSATION_CHOICES.map((choice) => (
          <label key={choice.value} className="flex min-h-9 items-center gap-2 text-body">
            <input type="radio" name={`${choiceLabel}-conversation`} value={choice.value} checked={conversation === choice.value} className="accent-primary" onChange={() => { setConversation(choice.value); }} />
            {choice.label}
          </label>
        ))}
        <p className="m-0 text-xs text-muted-foreground">
          {conversation === "new" ? "会話の履歴は引き継ぎません。話し合いの記録とスレッドは、再起動した後も参照できます。" : "前のアカウントの会話の続きから再開します。"}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button disabled={restarting || target.trim() === ""} onClick={() => { onRestart({ account: target.trim(), resume: conversation === "resume" }); }}>
          {restarting ? <Icon name="spin" className="animate-spin" /> : <Icon name="refresh" />}
          {restarting ? "再起動中" : "再起動"}
        </Button>
        <Button variant="outline" disabled={restarting} onClick={onCancel}>
          <Icon name="x" />
          キャンセル
        </Button>
      </div>
    </div>
  );
};

export const SessionAccountField = ({ account, specified, restarting, error, onRestart }: SessionAccountFieldProps) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <span className="text-small font-medium">使用中のアカウント</span>
        <div className="flex flex-wrap items-center gap-2">
          <code className="min-w-0 rounded-sm bg-muted px-1.5 py-0.5 text-small wrap-anywhere">{account ?? "なし"}</code>
          {account === null ? null : <span className="text-xs text-muted-foreground">{specified ? "指定したアカウント" : "claude-balancer が選んだアカウント"}</span>}
        </div>
      </div>
      {open ? (
        <SwitchForm restarting={restarting} error={error} onRestart={onRestart} onCancel={() => { setOpen(false); }} />
      ) : (
        <Button variant="outline" className="self-start" disabled={account === null || restarting} onClick={() => { setOpen(true); }}>
          <Icon name="updown" />
          アカウント切り替え
        </Button>
      )}
    </div>
  );
};
