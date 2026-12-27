// CLAUDE.md のペインの本文のタブ。本文を描いて表示し、見出しの「編集する」で Markdown のまま編集して保存待ちに溜める
import { Button, Textarea } from "@mantine/core";
import { useId, useState } from "react";

import { CommentScope } from "@/features/detail/detail-panel/components/comment-scope";
import { Icon } from "@/shared/components/icon";
import { MarkdownBody } from "@/shared/components/markdown-body";
import { PendingButton } from "@/shared/components/pending-button";

import classes from "./workspace-rule-field.module.css";

type WorkspaceRuleFieldProps = {
  /** 本文が無い場合に出す文。null なら何も出さない（参照できない理由を上に出している） */
  emptyText: string | null;
  /** コメントの向け先 */
  target: string;
  /** ファイル名（入力欄の名前） */
  name: string;
  /** 本文。ファイルが無ければ null */
  content: string | null;
  /** 保存待ちに溜めた本文。溜めていなければ null */
  staged: string | null;
  /** 溜めた編集を書き込めない理由（溜めた後に CLAUDE.md が書き換わった 等）。無ければ null */
  blocked: string | null;
  /** 溜める依頼の応答を待っているか */
  staging: boolean;
  /** 編集した本文を保存待ちに溜め、溜め終えたら `done` を呼ぶ */
  onStage: (input: { text: string; done: () => void }) => void;
  /** 溜めた編集を取り消す */
  onDiscard: () => void;
  /** 適用していない本文の入力があるかが変わった */
  onDirtyChange?: (dirty: boolean) => void;
  /** 本文の入力を出しているか（見出しの「編集する」で切り替える） */
  editing: boolean;
  /** 本文の表示へ戻すとき（適用し終えた・キャンセルした） */
  onLeave: () => void;
  /** 入力中の本文。入力していなければ null。省くとこの部品の中で持つ */
  draft?: string | null;
  /** 入力中の本文が変わった（本文の表示へ戻ったら null） */
  onDraftChange?: (draft: string | null) => void;
};

/** 本文を Markdown のまま編集する入力欄。ペインの高さいっぱいに広げる。入力中の本文は使用する側が持つ（ペインと全画面を行き来しても残す） */
const Editor = ({ name, initial, text, staging, onText, onStage, onCancel, onDirtyChange }: { name: string; initial: string; text: string; staging: boolean; onText: (text: string) => void; onStage: (text: string) => void; onCancel: () => void; onDirtyChange: (dirty: boolean) => void }) => {
  const inputId = useId();
  return (
    <div className={classes.editor}>
      <label htmlFor={inputId} className={classes.srOnly}>
        {`${name} の本文`}
      </label>
      <Textarea id={inputId} value={text} rows={12} spellCheck={false} classNames={{ root: classes.textarea, input: classes.textareaInput }} onChange={(event) => {
          onText(event.target.value);
          onDirtyChange(event.target.value !== initial);
        }} />
      <div className={classes.actions}>
        <PendingButton
          pending={staging}
          onClick={() => {
            // 変えていなければ溜めずに閉じる
            if (text === initial) onCancel();
            else onStage(text);
          }}
        >
          <Icon name="layers" />
          適用
        </PendingButton>
        <Button variant="default" disabled={staging} onClick={onCancel}>
          キャンセル
        </Button>
      </div>
    </div>
  );
};

export const WorkspaceRuleField = ({ emptyText, target, name, content, staged, blocked, staging, onStage, onDiscard, onDirtyChange = () => {}, editing, onLeave, draft: draftProp, onDraftChange }: WorkspaceRuleFieldProps) => {
  const [ownDraft, setOwnDraft] = useState<string | null>(null);
  const draft = draftProp === undefined ? ownDraft : draftProp;
  const setDraft = onDraftChange ?? setOwnDraft;
  const shown = staged ?? content;
  // 本文の表示に戻ったら、適用していない入力は無くなる
  const leave = (): void => {
    setDraft(null);
    onLeave();
    onDirtyChange(false);
  };
  return (
    <div className={classes.editor}>
      {blocked === null ? null : (
        <div role="alert" className={classes.view}>
          <p className={classes.error}>
            <Icon name="alert" className={classes.icon} />
            <span className={classes.errorText}>{blocked}</span>
          </p>
          <Button variant="default" className={classes.retry} onClick={onDiscard}>
            <Icon name="undo" />
            編集を取り消す
          </Button>
        </div>
      )}
      {editing ? (
        <Editor
          name={name}
          initial={shown ?? ""}
          text={draft ?? shown ?? ""}
          staging={staging}
          onText={setDraft}
          onStage={(text) => { onStage({ text, done: leave }); }}
          onCancel={leave}
          onDirtyChange={onDirtyChange}
        />
      ) : shown === null ? (
        emptyText === null ? null : <p className={classes.empty}>{emptyText}</p>
      ) : (
        // 本文の選んだ箇所へのコメントのマーカーと入口を、項目の本文と同じく出す
        <CommentScope id={target} valueKey={null}>
          <MarkdownBody source={shown} fold={false} showLoading />
        </CommentScope>
      )}
    </div>
  );
};
