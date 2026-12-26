// 資料の画面（画面設計『資料.tsx』）。カード（既定）・ボード・表で確認する。カード・ボードは「並べ替え」の順（既定は更新日時の新しい順）に並べる
import { DocCard, DocCards } from "@/features/docs/docs/components/doc-cards";
import { AddedCard, addedCards, Board, boardColumns } from "@/shared/components/board";
import { BodyFormatBadge } from "@/shared/components/body-format-badge";
import { ExternalDocBadge, externalSourceText } from "@/shared/components/external-doc-badge";
import { commonColumns } from "@/shared/components/list-columns";
import { ListScreen } from "@/shared/components/list-screen";
import type { TableColumn } from "@/shared/components/table";
import { statusesOf } from "@/shared/core/kinds";
import { docFormatOf, type ExternalDoc, type ExternalDocState, type Item, type RecordIndex } from "@/shared/core/records";
import { useRecords } from "@/shared/hooks/use-records";

import classes from "./docs-screen.module.css";

const VIEWS = [
  { key: "cards", label: "カード" },
  { key: "board", label: "ボード" },
  { key: "table", label: "表" },
] as const;

const NO_VALUE_MARK = "—";

/** 資料の画面に並べる範囲。`workspace` はワークスペースで作った資料、`external` は外部の資料 */
type DocsScope = "workspace" | "external";

/** 範囲に並べる資料か */
const inScope = (scope: DocsScope) => (item: Item): boolean => ("external" in item) === (scope === "external");

const docColumns = (scope: DocsScope) => ({ index }: { index: RecordIndex }): TableColumn[] => {
  const common = commonColumns();
  const externalDocs = index.data.external_docs;
  const formatOf = (row: Record<string, unknown>) => docFormatOf({ item: row as Item, state: externalDocs?.[String(row["id"])] });
  return [
    common.id,
    common.title(),
    common.status(statusesOf("docs")),
    common.text({ key: "doc_type", label: "種類", filterable: true }),
    {
      key: "body_format",
      label: "形式",
      filterable: true,
      order: ["MD", "HTML"],
      get: (row) => {
        const format = formatOf(row);
        return format === null ? "" : format.toUpperCase();
      },
      cell: (row) => {
        const format = formatOf(row);
        return format === null ? <span className={classes.none}>{NO_VALUE_MARK}</span> : <BodyFormatBadge format={format} />;
      },
    },
    // 配信元の列は、外部の資料を並べる「外部」タブの表のみに出す
    ...(scope === "external" ? [{
      key: "external",
      label: "配信元",
      filterable: true,
      get: (row) => {
        const external = row["external"] as ExternalDoc | undefined;
        return external === undefined ? "" : externalSourceText(external);
      },
      cell: (row) => {
        const external = row["external"] as ExternalDoc | undefined;
        return external === undefined ? <span className={classes.none}>{NO_VALUE_MARK}</span> : <ExternalDocBadge external={external} />;
      },
    } satisfies TableColumn] : []),
    common.tags,
    common.created,
    common.updated,
  ];
};

type DocsScreenProps = { drawerOpen: boolean; onCloseDrawer: () => void; scope?: DocsScope };

/** 外部の資料が 1 件も無い「外部」タブの文言 */
const NO_EXTERNAL_TEXT = "外部の資料はありません。MindStella のセッションに、ほかのリポジトリの文書を資料として登録するよう依頼すると、ここに並びます。";

export const DocsScreen = ({ drawerOpen, onCloseDrawer, scope = "workspace" }: DocsScreenProps) => {
  const { index } = useRecords();
  const externalDocs: Record<string, ExternalDocState> | undefined = index?.data.external_docs;
  return (
  <ListScreen
    kind="docs"
    // 「外部」タブは絞り込みの条件・スクロール位置を資料のタブと分けて持つ
    tab={scope === "external" ? "external" : "docs"}
    views={[...VIEWS]}
    columnsOf={docColumns(scope)}
    rowFilter={inScope(scope)}
    // 外部の資料は MindStella のセッションが登録する。「外部」タブには項目の追加のボタンを出さない
    addable={scope === "workspace"}
    // 「外部」タブで外部の資料が 1 件も無い: 表示形式によらず、一覧の代わりに無い理由と登録の方法を出す
    {...(scope === "external" ? { emptyContent: <p className={classes.empty}>{NO_EXTERNAL_TEXT}</p> } : {})}
    drawerOpen={drawerOpen}
    onCloseDrawer={onCloseDrawer}
    content={({ view, lookup, shown, sort, filters, marks, comments, edit, onOpen, onOpenAdded, selectedId, onSelectTag, scrollRef, paging, favorites, favoritesFirst, onToggleFavorite, favoritesDisabled }) => {
      if (view === "board") {
        return (
          <Board
            scrollRef={scrollRef}
            paging={paging}
            columns={boardColumns({ items: shown, statuses: statusesOf("docs"), statusFilter: filters["status"] ?? [] })}
            sort={sort}
            emptyText="資料はありません。"
            added={addedCards({ edit, statuses: statusesOf("docs") })}
            selectedId={selectedId}
            onOpen={({ id }) => { onOpen(id); }}
            onOpenAdded={onOpenAdded}
            card={({ item }) => <DocCard key={item.id} doc={item} lookup={lookup} inBoard selected={item.id === selectedId} marks={marks} comments={comments} edit={edit} externalState={externalDocs?.[item.id]} onOpen={onOpen} onSelectTag={onSelectTag} favorite={{ on: favorites.has(item.id), onToggle: () => { onToggleFavorite(item.id); }, disabled: favoritesDisabled }} />}
          />
        );
      }
      const adds = edit?.adds ?? [];
      return shown.length === 0 && adds.length === 0 ? (
        <p className={classes.empty}>該当する資料はありません。別の条件を試してください。</p>
      ) : (
        // カードの列の数は、詳細パネルで狭くなる領域の幅で切り替える
        <div className={classes.cardsArea}>
        <div ref={scrollRef} className={classes.cards}>
          {adds.map((item) => (
            <AddedCard key={item.id} item={item} mark={edit?.marks[item.id] ?? "pending"} onOpen={onOpenAdded} />
          ))}
          <DocCards docs={shown} lookup={lookup} sort={sort} selectedId={selectedId} marks={marks} comments={comments} edit={edit} onOpen={({ id }) => { onOpen(id); }} onSelectTag={onSelectTag} favorites={favorites} favoritesFirst={favoritesFirst} onToggleFavorite={onToggleFavorite} favoritesDisabled={favoritesDisabled} externalDocs={externalDocs} />
        </div>
        </div>
      );
    }}
  />
  );
};
