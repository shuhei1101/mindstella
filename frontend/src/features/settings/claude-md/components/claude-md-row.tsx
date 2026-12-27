// 「CLAUDE.md」タブの一覧の 1 行。絶対パス・リンク先の実体のパス・取り込み・未作成・参照できない理由・保存待ちを表示し、押すと右のペインに開く
import { Icon } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";
import { PathText } from "@/shared/components/path-text";
import { PendingMark } from "@/shared/components/pending-mark";
import { UNREADABLE_TEXTS, type ClaudeMdRow as Row } from "@/shared/core/claude-md";
import type { PendingMarkKind } from "@/shared/core/edits";

import classes from "./claude-md-row.module.css";

type ClaudeMdRowProps = {
  row: Row;
  selected: boolean;
  pending: PendingMarkKind | null;
  onOpen: (id: string) => void;
};

export const ClaudeMdRow = ({ row: { file, depth }, selected, pending, onOpen }: ClaudeMdRowProps) => (
  <li className={classes.item}>
    <button type="button" data-claude-md={file.id} data-depth={depth} aria-current={selected || undefined} className={classes.row} onClick={() => { onOpen(file.id); }}>
      <span className={classes.line}>
        {depth === 0 ? null : <OutlineBadge label="取り込み" icon="imported" shape="plain" className={classes.imported} />}
        <PathText path={file.path} emphasizeName />
        {file.status === "missing" ? <OutlineBadge label="未作成" className={classes.missing} /> : null}
        {pending === null ? null : <PendingMark kind={pending} />}
      </span>
      {file.real_path === null ? null : (
        <span className={classes.sub}>
          <span className={classes.label}>リンク先</span>
          <PathText path={file.real_path} />
        </span>
      )}
      {file.reason === null ? null : (
        <span className={classes.reason}>
          <Icon name="alert" className={classes.alert} />
          {UNREADABLE_TEXTS[file.reason]}
        </span>
      )}
    </button>
  </li>
);
