// 概要の画面（画面設計『概要.tsx』）。トップバーと、未読の AI の書き込み・未決定・要見直し・確認中の資料のタイルを描き、記録が読み込めないときは detail の行を出す
import { useQuery } from "@tanstack/react-query";

import { ListTile, type ListTileRow } from "@/features/overview/overview/components/list-tile";
import type { Item, Kind, Records, Thread } from "@/shared/api/generated/model";
import { formatJst } from "@/shared/core/format";
import { statusWith } from "@/shared/core/kinds";
import { compareIds } from "@/shared/core/records";
import type { PreviewSearch } from "@/shared/core/preview-search";
import { recordsQuery, threadsQuery } from "@/shared/hooks/preview-queries";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRecordLookup } from "@/shared/hooks/use-record-lookup";
import { useRecords } from "@/shared/hooks/use-records";
import { useVisibleKinds } from "@/shared/hooks/use-visible-kinds";

import classes from "./overview-screen.module.css";

/** 状態がその値の項目を、連番の順に行にする */
const rowsOf = ({ items, status }: { items: readonly Item[]; status: string }): ListTileRow[] =>
  items
    .filter((item) => item.status === status)
    .sort((a, b) => compareIds(a.id, b.id))
    .map((item) => ({ id: item.id, label: item.title, status: item.status }));

/** 未読の AI の書き込みを持つオープンのスレッドを、最後の未読の書き込みの新しい順に行にする */
const unreadRows = (threads: readonly Thread[]): ListTileRow[] =>
  threads
    .filter((thread) => thread.status === "open")
    .flatMap((thread) => {
      const unseen = thread.posts.filter((post) => post["author"] === "ai" && !post.seen);
      const last = unseen.at(-1)?.["created"];
      if (typeof last !== "string") return [];
      const summary = typeof thread["summary"] === "string" ? thread["summary"] : "";
      return [{ row: { id: thread.id, prefix: thread.id, label: summary, note: formatJst(last) }, last }];
    })
    .sort((a, b) => (a.last < b.last ? 1 : a.last > b.last ? -1 : 0))
    .map(({ row }) => row);

const Tiles = ({ records, threads, visible }: { records: Records; threads: readonly Thread[]; visible: ReadonlySet<Kind> }) => {
  const { openList, openThread, openItem: openDetail } = usePreviewSearch();
  const { index } = useRecords();
  const { lookup } = useRecordLookup({ index, onOpenItem: (id) => { openDetail({ id }); } });
  const openItem = (kind: Kind) => (id: string) => {
    openList({ tab: kind, patch: { id } });
  };
  const listLink = ({ shown, tab, view, f }: { shown: boolean; tab: Kind; view: PreviewSearch["view"]; f: Record<string, string> }) =>
    shown
      ? () => {
          openList({ tab, patch: { view, f } });
        }
      : undefined;
  const unread = unreadRows(threads);
  const decisionsShown = visible.has("decisions");
  return (
    <>
      <header className={classes.header}>
        {records.settings.description === undefined ? null : (
          <p id="overview-description" className={classes.description}>
            {records.settings.description}
          </p>
        )}
        {/* eslint-disable-next-line no-restricted-syntax -- 話し合いの概要の文で、記録の項目・スレッドのタイトルではない */}
        <h1 className={classes.title}>{records.settings.summary}</h1>
      </header>
      <div className={classes.summary}>
        <ListTile
          tileId="tile-unread"
          headingId="h-unread"
          icon="comment"
          title="未読の AI の書き込み"
          lookup={lookup}
          rows={unread}
          emptyText="未読の AI の書き込みはありません。"
          onOpen={openThread}
          onShowAll={() => {
            openThread(null);
          }}
        />
        <ListTile
          tileId="tile-open"
          headingId="h-open"
          icon="decision"
          title="未決定の検討事項"
          lookup={lookup}
          rows={rowsOf({ items: records.decisions, status: statusWith({ kind: "decisions", role: "undecided" }) })}
          emptyText="未決定の検討事項はありません。"
          onOpen={openItem("decisions")}
          onShowAll={listLink({ shown: decisionsShown, tab: "decisions", view: "table", f: { status: statusWith({ kind: "decisions", role: "undecided" }) } })}
        />
        <ListTile
          tileId="tile-review"
          headingId="h-review"
          icon="alert"
          title="要見直し"
          lookup={lookup}
          rows={rowsOf({ items: records.decisions, status: statusWith({ kind: "decisions", role: "needs_review" }) })}
          emptyText="要見直しの検討事項はありません。"
          onOpen={openItem("decisions")}
          onShowAll={listLink({ shown: decisionsShown, tab: "decisions", view: "table", f: { status: statusWith({ kind: "decisions", role: "needs_review" }) } })}
        />
        <ListTile
          tileId="tile-docs"
          headingId="h-docs"
          icon="doc"
          title="確認中の資料"
          lookup={lookup}
          rows={rowsOf({ items: records.docs, status: statusWith({ kind: "docs", role: "in_review" }) })}
          emptyText="確認中の資料はありません。"
          onOpen={openItem("docs")}
          onShowAll={listLink({ shown: visible.has("docs"), tab: "docs", view: "cards", f: { status: statusWith({ kind: "docs", role: "in_review" }) } })}
        />
      </div>
    </>
  );
};

export const OverviewScreen = () => {
  const records = useQuery(recordsQuery());
  const threads = useQuery(threadsQuery());
  const visible = useVisibleKinds();
  const data = records.data?.status === 200 ? records.data.data : undefined;
  const threadList = threads.data?.status === 200 ? threads.data.data.threads : [];
  return (
    // タイルの並び・文字の大きさ・余白は、詳細パネルで狭くなる領域の幅で切り替える
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- キーボードでスクロールできるようにする
    <main id="main" data-scroll-restoration-id="screen:overview" tabIndex={0} aria-label="概要" className={classes.main}>
      <div className={classes.tiles}>{data === undefined ? null : <Tiles records={data} threads={threadList} visible={visible} />}</div>
    </main>
  );
};
