// ワークスペースルールのペインの本文のタブ。ワークスペースの直下の CLAUDE.md の本文を描いて表示し、見出しの「編集する」で Markdown のまま編集して保存待ちに溜める
import { Button, Textarea } from "@mantine/core";
import { useId, useState } from "react";

import { CommentScope } from "@/features/detail/detail-panel/components/comment-scope";
import { Icon } from "@/shared/components/icon";
import { MarkdownBody } from "@/shared/components/markdown-body";
import { WORKSPACE_RULE_TARGET } from "@/shared/core/edits";
import { PendingButton } from "@/shared/components/pending-button";

import type { RuleKey, useWorkspaceRule } from "../use-workspace-rule";

import classes from "./workspace-rule-field.module.css";

/** ルールごとの説明と、入力欄の名前・ファイル名 */
const RULE_TEXTS = {
  local: { note: "このワークスペースのみに適用する決まりです。AI も毎ターン追記・修正します。", label: "ローカルルールの本文", file: "CLAUDE.local.md" },
  workspace: { note: "全てのワークスペースに適用する決まりです。変更は、コメントで AI に依頼してください。", label: "ワークスペースルールの本文", file: "CLAUDE.md" },
} as const satisfies Record<RuleKey, { note: string; label: string; file: string }>;

/** `rule=1` の前の表示の説明 */
const SINGLE_TEXTS = { note: "ワークスペースの直下の CLAUDE.md です。AI が覚えておく決まりを記載し、AI も毎ターン追記・修正します。", label: "ワークスペースルールの本文", file: "CLAUDE.md" } as const;

/** ワークスペースルールが原本へのリンクでない場合に出す説明 */
const StateNote = ({ state, path }: { state: ReturnType<typeof useWorkspaceRule>["state"]; path: string | null }) => {
  if (state === "file") return <p className={classes.notice}><Icon name="alert" className={classes.icon} /><span className={classes.errorText}>原本へのリンクではないファイルです。内容はこのワークスペースのみに適用され、全てのワークスペースに共通の決まりは適用されません。</span></p>;
  if (state === "broken") return <p role="alert" className={`${classes.notice} ${classes.problem}`}><Icon name="alert" className={classes.icon} /><span className={classes.errorText}>原本のファイルがありません: {path}</span></p>;
  return null;
};

type WorkspaceRuleFieldProps = {
  /** 表示するルール。null は`rule=1` の前の表示 */
  rule?: RuleKey | null;
  /** コメントの向けた先 */
  target?: string;
  /** ワークスペースルールの配置の状態 */
  state?: ReturnType<typeof useWorkspaceRule>["state"];
  /** 表示しているファイルの絶対パス */
  path?: string | null;
  /** CLAUDE.md の本文。ファイルが無ければ null */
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
const Editor = ({ label, initial, text, staging, onText, onStage, onCancel, onDirtyChange }: { label: string; initial: string; text: string; staging: boolean; onText: (text: string) => void; onStage: (text: string) => void; onCancel: () => void; onDirtyChange: (dirty: boolean) => void }) => {
  const inputId = useId();
  return (
    <div className={classes.editor}>
      <label htmlFor={inputId} className={classes.srOnly}>
        {label}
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

export const WorkspaceRuleField = ({ rule = null, target = WORKSPACE_RULE_TARGET, state = "linked", path = null, content, staged, blocked, staging, onStage, onDiscard, onDirtyChange = () => {}, editing, onLeave, draft: draftProp, onDraftChange }: WorkspaceRuleFieldProps) => {
  const [ownDraft, setOwnDraft] = useState<string | null>(null);
  const draft = draftProp === undefined ? ownDraft : draftProp;
  const setDraft = onDraftChange ?? setOwnDraft;
  const shown = staged ?? content;
  const texts = rule === null ? SINGLE_TEXTS : RULE_TEXTS[rule];
  // 本文の表示に戻ったら、適用していない入力は無くなる
  const leave = (): void => {
    setDraft(null);
    onLeave();
    onDirtyChange(false);
  };
  return (
    <div className={classes.editor}>
      {/* 通常のファイルは全てのワークスペースに適用されないため、適用の範囲は下の説明で示す */}
      {state === "file" ? null : <p className={classes.note}>{texts.note}</p>}
      <StateNote state={state} path={path} />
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
          label={texts.label}
          initial={shown ?? ""}
          text={draft ?? shown ?? ""}
          staging={staging}
          onText={setDraft}
          onStage={(text) => { onStage({ text, done: leave }); }}
          onCancel={leave}
          onDirtyChange={onDirtyChange}
        />
      ) : shown === null && rule === "workspace" ? (
        // 参照先の無いリンクは、上の理由のみを出す
        state === "missing" ? <p className={classes.empty}>まだ配置されていません。設定ファイル ~/.config/mindstella/settings.yaml の repository.path に、MindStella のリポジトリの場所を指定してください。</p> : null
      ) : shown === null ? (
        <p className={classes.empty}>{texts.file} はありません。見出しの「編集する」から記載できます。</p>
      ) : (
        // 本文の選んだ箇所へのコメントのマーカーと入口を、項目の本文と同じく出す
        <CommentScope id={target} valueKey={null}>
          <MarkdownBody source={shown} fold={false} showLoading />
        </CommentScope>
      )}
    </div>
  );
};
