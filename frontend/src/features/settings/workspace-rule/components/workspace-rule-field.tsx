// ルールのペインの本文のタブ。ルールの説明・状態の知らせ・本文を描いて表示し、ローカルルールは見出しの「編集する」で Markdown のまま編集して保存待ちに溜める
import { Button, Textarea } from "@mantine/core";
import { useId, useState } from "react";

import { CommentScope } from "@/features/detail/detail-panel/components/comment-scope";
import { Icon } from "@/shared/components/icon";
import { MarkdownBody } from "@/shared/components/markdown-body";
import { PendingButton } from "@/shared/components/pending-button";
import type { RuleState } from "@/shared/api/generated/model";
import { RULES, type RuleKey } from "@/shared/core/edits";

import classes from "./workspace-rule-field.module.css";

/** ルールごとの、説明と、向き先の無いリンクの知らせの頭と、配置されていないときの文 */
const RULE_TEXTS = {
  local: {
    note: "このワークスペースのみに適用する決まりです。AI も毎ターン追記・修正します。",
    broken: "リンクの向き先のファイルがありません",
    missing: "CLAUDE.local.md はありません。見出しの「編集する」から記載できます。",
  },
  workspace: {
    note: "全てのワークスペースに適用する決まりです。変更は、コメントで AI に依頼してください。",
    broken: "原本のファイルがありません",
    missing: "まだ配置されていません。設定ファイル ~/.config/mindstella/settings.yaml の repository.path に、MindStella のリポジトリの場所を指定してください。",
  },
} as const satisfies Record<RuleKey, { note: string; broken: string; missing: string }>;

type StateNoteProps = { rule: RuleKey; state: RuleState | null; linkTo: string | null };

/** ルールのファイルが本来の状態でない場合に出す知らせ。ローカルルールは通常のファイルのため、向き先の無いリンクだけを知らせる */
const StateNote = ({ rule, state, linkTo }: StateNoteProps) => {
  if (state === "broken") return <p role="alert" className={`${classes.notice} ${classes.problem}`}><Icon name="alert" className={classes.icon} /><span className={classes.errorText}>{RULE_TEXTS[rule].broken}: {linkTo}</span></p>;
  if (state !== "file" || rule === "local") return null;
  return <p className={classes.notice}><Icon name="alert" className={classes.icon} /><span className={classes.errorText}>原本へのリンクではないファイルです。内容はこのワークスペースのみに適用され、全てのワークスペースに共通の決まりは適用されません。</span></p>;
};

type WorkspaceRuleFieldProps = {
  /** 表示するルール */
  rule: RuleKey;
  /** ルールのファイルの状態。読み込む前は null */
  state: RuleState | null;
  /** リンクの向き先の絶対パス。リンクでなければ null */
  linkTo: string | null;
  /** ルールのファイルの本文。ファイルか向き先が無ければ null */
  content: string | null;
  /** 保存待ちに溜めた本文。溜めていなければ null */
  staged: string | null;
  /** 溜めた編集を書き込めない理由（溜めた後にファイルが書き換わった 等）。無ければ null */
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

export const WorkspaceRuleField = ({ rule, state, linkTo, content, staged, blocked, staging, onStage, onDiscard, onDirtyChange = () => {}, editing, onLeave, draft: draftProp, onDraftChange }: WorkspaceRuleFieldProps) => {
  const [ownDraft, setOwnDraft] = useState<string | null>(null);
  const draft = draftProp === undefined ? ownDraft : draftProp;
  const setDraft = onDraftChange ?? setOwnDraft;
  const shown = staged ?? content;
  const texts = RULE_TEXTS[rule];
  // 本文の表示に戻ったら、適用していない入力は無くなる
  const leave = (): void => {
    setDraft(null);
    onLeave();
    onDirtyChange(false);
  };
  return (
    <div className={classes.editor}>
      {/* 原本へのリンクでないファイルは全てのワークスペースに適用されないため、適用の範囲は下の知らせで示す */}
      {state === "file" && rule === "workspace" ? null : <p className={classes.note}>{texts.note}</p>}
      <StateNote rule={rule} state={state} linkTo={linkTo} />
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
          label={`${RULES[rule].title}の本文`}
          initial={shown ?? ""}
          text={draft ?? shown ?? ""}
          staging={staging}
          onText={setDraft}
          onStage={(text) => { onStage({ text, done: leave }); }}
          onCancel={leave}
          onDirtyChange={onDirtyChange}
        />
      ) : shown === null ? (
        // 向き先の無いリンクは、上の知らせだけを出す
        state === "missing" ? <p className={classes.empty}>{texts.missing}</p> : null
      ) : (
        // 本文の選んだ箇所へのコメントのマーカーと入口を、項目の本文と同じく出す
        <CommentScope id={RULES[rule].target} valueKey={null}>
          <MarkdownBody source={shown} fold={false} showLoading />
        </CommentScope>
      )}
    </div>
  );
};
