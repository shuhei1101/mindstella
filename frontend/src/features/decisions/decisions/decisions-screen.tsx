// 検討事項の画面（画面設計『検討事項.tsx』）。ボード（既定）・表で確認する
import { addedCards, Board, boardColumns, ItemCard } from "@/shared/components/board";
import { commonColumns, IdLinks } from "@/shared/components/list-columns";
import { ListScreen } from "@/shared/components/list-screen";
import type { TableColumn } from "@/shared/components/table";
import { statusesOf, statusWith } from "@/shared/core/kinds";
import { type Item, type RecordIndex, refsOf, titleOf } from "@/shared/core/records";

/** 着手可否を出す状態（未決定） */
const UNDECIDED = statusWith({ kind: "decisions", role: "undecided" });

const VIEWS = [
  { key: "board", label: "ボード" },
  { key: "table", label: "表" },
] as const;

const decisionColumns = ({ index, onOpen }: { index: RecordIndex; onOpen: (id: string) => void }): TableColumn[] => {
  const common = commonColumns();
  return [
    common.id,
    common.title(),
    common.status(statusesOf("decisions")),
    common.text({ key: "weight", label: "影響度", filterable: true, order: ["大", "中", "小"] }),
    { key: "ready", label: "着手可否", filterable: true, order: ["着手可能", "前提待ち", "なし"], get: (row) => (row["status"] !== UNDECIDED ? "なし" : index.readyIds.has(row.id) ? "着手可能" : "前提待ち") },
    { key: "depends_on", label: "前提", get: (row) => refsOf({ item: row as unknown as Item, type: "depends_on" }), cell: (row) => <IdLinks ids={refsOf({ item: row as unknown as Item, type: "depends_on" })} titleOf={(id) => titleOf({ index, id })} onOpen={onOpen} /> },
    common.tags,
    common.created,
    common.updated,
  ];
};

type DecisionsScreenProps = { drawerOpen: boolean; onCloseDrawer: () => void };

export const DecisionsScreen = ({ drawerOpen, onCloseDrawer }: DecisionsScreenProps) => {
  return (
    <ListScreen
      kind="decisions"
      views={[...VIEWS]}
      columnsOf={decisionColumns}
      drawerOpen={drawerOpen}
      onCloseDrawer={onCloseDrawer}
      content={({ index, lookup, shown, filters, marks, comments, chosen, edit, onOpen, onOpenAdded, selectedId, onSelectTag, scrollRef, paging, sort, favorites, onToggleFavorite, favoritesDisabled }) => (
        <Board
        scrollRef={scrollRef}
        paging={paging}
          columns={boardColumns({ items: shown, statuses: statusesOf("decisions"), statusFilter: filters["status"] ?? [] })}
          sort={sort}
          emptyText="検討事項はありません。"
          added={addedCards({ edit, statuses: statusesOf("decisions") })}
          selectedId={selectedId}
          onOpen={({ id }) => { onOpen(id); }}
          onOpenAdded={onOpenAdded}
          card={({ item }) => <ItemCard key={item.id} index={index} lookup={lookup} item={item} meta={[]} links={refsOf({ item, type: "depends_on" })} marks={marks} comments={comments} chosen={chosen} edit={edit} onSelectTag={onSelectTag} favorite={{ on: favorites.has(item.id), onToggle: () => { onToggleFavorite(item.id); }, disabled: favoritesDisabled }} />}
        />
      )}
    />
  );
};
