// 「CLAUDE.md」タブの画面。セッションに適用される CLAUDE.md を、適用範囲ごとの見出しで区切り、作業フォルダに近い順に並べる
import { useState } from "react";

import { ClaudeMdRow } from "@/features/settings/claude-md/components/claude-md-row";
import { Icon } from "@/shared/components/icon";
import { LibraryLoading } from "@/shared/components/library-loading";
import { PendingButton } from "@/shared/components/pending-button";
import { claudeMdSections } from "@/shared/core/claude-md";
import { pendingMarkOf } from "@/shared/core/edits";
import { useClaudeMdList } from "@/shared/hooks/use-claude-md";
import { useListScroll } from "@/shared/hooks/use-list-scroll";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

import classes from "./claude-md-screen.module.css";

const NO_PAGES = {};

type ClaudeMdScreenProps = {
  /** 右のペインに開いているファイル。開いていなければ null */
  selectedId: string | null;
  onOpen: (id: string) => void;
};

export const ClaudeMdScreen = ({ selectedId, onOpen }: ClaudeMdScreenProps) => {
  const { files, loaded, failed, retrying, retry } = useClaudeMdList();
  const { edits } = useRecords();
  const blocked = new Set(useEditSessionStore((state) => state.blocked).map((entry) => entry.id));
  const scroller = useListScroll({ key: "claude-md", pages: NO_PAGES, ready: loaded });
  const [startedAt] = useState(() => performance.now());
  if (failed) {
    return (
      <div role="alert" className={classes.failed}>
        <p className={classes.error}>
          <Icon name="alert" className={classes.icon} />
          CLAUDE.md の一覧を読み込めませんでした。
        </p>
        <PendingButton variant="default" pending={retrying} data-focus="claude-md-retry" onClick={retry}>
          再試行
        </PendingButton>
      </div>
    );
  }
  if (!loaded) return <div className={classes.screen}><LibraryLoading startedAt={startedAt} target="CLAUDE.md の一覧" /></div>;
  return (
    <div ref={scroller} className={classes.screen}>
      {claudeMdSections(files).map(({ key, label, rows }) => (
        <section key={key} aria-labelledby={`claude-md-${key}`} className={classes.section}>
          <h2 id={`claude-md-${key}`} className={classes.heading}>
            {label}
          </h2>
          <ol className={classes.list}>
            {rows.map((row) => (
              <ClaudeMdRow key={row.file.id} row={row} selected={row.file.id === selectedId} pending={pendingMarkOf({ edits, blocked, target: row.file.target })} onOpen={onOpen} />
            ))}
          </ol>
        </section>
      ))}
    </div>
  );
};
