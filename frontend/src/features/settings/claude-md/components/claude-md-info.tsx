// CLAUDE.md のペインの本文の上に出す、適用範囲・絶対パス・リンク先の実体のパスと、画面から編集できない理由か編集の影響の範囲
import { Button } from "@mantine/core";
import { useId, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";
import { PathText } from "@/shared/components/path-text";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { CLAUDE_MD_SCOPES, LOCAL_CLAUDE_MD_ID, WORKSPACE_CLAUDE_MD_ID } from "@/shared/core/claude-md";
import { useOverflows } from "@/shared/hooks/use-overflows";

import classes from "./claude-md-info.module.css";

/** 見出しとパスの 1 行。パスが長い場合は折りたたみ、「続きを表示」で全文を開く */
const PathLine = ({ head, name, path }: { head: ReactNode; /** 開閉のボタンの読み上げの名前に使用するパスの種類 */ name: string; path: string }) => {
  const pathId = useId();
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const exceeds = useOverflows({ box, axis: "block", open });
  return (
    <div className={classes.line}>
      {head}
      <div className={classes.value}>
        <div ref={box} id={pathId} data-open={open || undefined} className={classes.path}>
          <PathText path={path} />
        </div>
        {exceeds || open ? (
          <Button variant="subtle" className={classes.more} aria-expanded={open} aria-controls={pathId} aria-label={open ? `${name}を折りたたむ` : `${name}の続きを表示`} onClick={() => { setOpen((value) => !value); }}>
            <Icon name={open ? "up" : "down"} />
            {open ? "折りたたむ" : "続きを表示"}
          </Button>
        ) : null}
      </div>
    </div>
  );
};

type ClaudeMdInfoProps = {
  file: ClaudeMdFile;
  editable: boolean;
  /** 適用範囲とパスだけを出すか（「コメント」のタブ） */
  brief?: boolean;
};

/** 決まりを適用する範囲の説明。無ければ null */
const rangeOf = ({ file, editable }: { file: ClaudeMdFile; editable: boolean }): string | null => {
  if (file.shared_original || (file.id === WORKSPACE_CLAUDE_MD_ID && file.status === "missing")) return "全てのワークスペースに適用する決まりです。";
  if (file.id === LOCAL_CLAUDE_MD_ID && !file.outside_workspace) return "このワークスペースのみに適用する決まりです。AI も毎ターン追記・修正します。";
  return editable && file.outside_workspace ? "変更は、ほかのワークスペースにも適用されます。" : null;
};

/** 適用する範囲の説明と、編集に関する補足。参照できないファイルは理由を本文に出すため、ここでは出さない */
const notesOf = ({ file, editable }: { file: ClaudeMdFile; editable: boolean }): string[] => {
  if (file.status === "unreadable") return [];
  const range = rangeOf({ file, editable });
  // まだ無い CLAUDE.md は配置の案内を本文に出すため、権限の補足を出さない
  const lacksPermission = !editable && (file.status === "ok" || file.id === LOCAL_CLAUDE_MD_ID);
  return [
    ...(range === null ? [] : [range]),
    ...(lacksPermission ? ["書き込む権限がないため、画面から編集できません。"] : []),
    ...(editable && file.git_tracked ? ["保存した変更は、Git にコミットされません。"] : []),
  ];
};

/** 直下の CLAUDE.md が原本へのリンクではなく、共通の決まりが適用されない状態か */
const isDetached = (file: ClaudeMdFile): boolean => file.id === WORKSPACE_CLAUDE_MD_ID && file.status === "ok" && !file.shared_original;

/** 共通の決まりが適用されないことの知らせ。実体がワークスペースの外にあるリンクは、ほかのワークスペースにも適用されうるため、適用する範囲を書かない */
const detachedTextOf = (file: ClaudeMdFile): string =>
  file.outside_workspace
    ? "原本ではないファイルを指すリンクです。全てのワークスペースに共通の決まりは適用されません。"
    : "原本へのリンクではないファイルです。内容はこのワークスペースのみに適用され、全てのワークスペースに共通の決まりは適用されません。";

export const ClaudeMdInfo = ({ file, editable, brief = false }: ClaudeMdInfoProps) => {
  const notes = brief ? [] : notesOf({ file, editable });
  return (
    <div className={classes.info}>
      <PathLine head={<OutlineBadge label={CLAUDE_MD_SCOPES.find((scope) => scope.key === file.scope)?.label ?? ""} className={classes.scope} />} name="パス" path={file.path} />
      {brief || file.real_path === null ? null : <PathLine head={<span className={classes.label}>リンク先</span>} name="リンク先のパス" path={file.real_path} />}
      {!brief && isDetached(file) ? (
        <p className={classes.alert}>
          <Icon name="alert" className={classes.icon} />
          <span>{detachedTextOf(file)}</span>
        </p>
      ) : null}
      {notes.map((note) => <p key={note} className={classes.note}>{note}</p>)}
    </div>
  );
};
