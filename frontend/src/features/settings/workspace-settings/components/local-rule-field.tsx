// 設定の画面の「ローカルルール」の区画。ワークスペースの直下の CLAUDE.md の本文を描いて表示し、Markdown のまま編集して保存待ちに溜める
import { useId, useState } from "react";

import { Icon } from "@/shared/components/icon";
import { MarkdownBody } from "@/shared/components/markdown-body";
import { PendingMark } from "@/shared/components/pending-mark";
import { Button } from "@/shared/components/ui/button";
import { Textarea } from "@/shared/components/ui/textarea";

/** 編集の入力欄の行の数 */
const EDITOR_ROWS = 12;

export type LocalRuleFieldProps = {
  /** CLAUDE.md の本文。ファイルが無ければ null */
  content: string | null;
  /** 保存待ちに溜めた本文。溜めていなければ null */
  staged: string | null;
  /** 溜めた編集を書き込めない理由（溜めた後に CLAUDE.md が書き換わった 等）。無ければ null */
  blocked: string | null;
  /** 溜める依頼の応答を待っているか */
  staging: boolean;
  /** 編集した本文を保存待ちに溜め、溜め終えたら `done` を呼ぶ */
  onStage: (text: string, done: () => void) => void;
  /** 溜めた編集を取り消す */
  onDiscard: () => void;
};

/** 本文を Markdown のまま編集する入力欄 */
const Editor = ({ initial, staging, onStage, onCancel }: { initial: string; staging: boolean; onStage: (text: string) => void; onCancel: () => void }) => {
  const [text, setText] = useState(initial);
  const inputId = useId();
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={inputId} className="sr-only">
        ローカルルールの本文
      </label>
      <Textarea id={inputId} rows={EDITOR_ROWS} value={text} spellCheck={false} className="font-mono" onChange={(event) => { setText(event.target.value); }} />
      <div className="flex gap-2">
        <Button
          pending={staging}
          onClick={() => {
            // 変えていなければ溜めずに閉じる
            if (text === initial) onCancel();
            else onStage(text);
          }}
        >
          <Icon name="layers" />
          適用
        </Button>
        <Button variant="outline" disabled={staging} onClick={onCancel}>
          キャンセル
        </Button>
      </div>
    </div>
  );
};

export const LocalRuleField = ({ content, staged, blocked, staging, onStage, onDiscard }: LocalRuleFieldProps) => {
  const [editing, setEditing] = useState(false);
  const shown = staged ?? content;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-1 text-small font-medium">
        <span>CLAUDE.md</span>
        {staged === null ? null : <PendingMark kind={blocked === null ? "pending" : "blocked"} compact />}
      </div>
      <p className="m-0 text-xs text-muted-foreground">ワークスペースの直下の CLAUDE.md です。AI が覚えておく決まりを記載し、AI も毎ターン追記・修正します。</p>
      {blocked === null ? null : (
        <div role="alert" className="flex flex-col gap-1 rounded-control border border-destructive p-2 text-small text-destructive">
          <p className="m-0 flex items-start gap-1">
            <Icon name="alert" className="size-4 flex-none" />
            <span className="min-w-0 wrap-anywhere">{blocked}</span>
          </p>
          <Button variant="outline" className="self-start" onClick={onDiscard}>
            <Icon name="undo" />
            編集を取り消す
          </Button>
        </div>
      )}
      {editing ? (
        <Editor
          initial={shown ?? ""}
          staging={staging}
          onStage={(text) => { onStage(text, () => { setEditing(false); }); }}
          onCancel={() => { setEditing(false); }}
        />
      ) : (
        <>
          {shown === null ? (
            <p className="m-0 rounded-control border border-dashed border-border p-3 text-small text-muted-foreground">CLAUDE.md はありません。</p>
          ) : (
            // 縦に長い本文をキーボードでもスクロールできるようにする
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            <div tabIndex={0} role="region" aria-label="CLAUDE.md の本文" className="max-h-96 min-w-0 overflow-auto rounded-control border border-border p-3">
              <MarkdownBody source={shown} fold={false} />
            </div>
          )}
          <Button variant="outline" className="self-start" onClick={() => { setEditing(true); }}>
            <Icon name="edit" />
            編集
          </Button>
        </>
      )}
    </div>
  );
};
