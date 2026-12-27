// タスクの画面（画面設計『タスク.tsx』）。ボード（既定）と表で確認する
import { addedCards, Board, boardColumns, ItemCard } from "@/shared/components/board";
import { commonColumns, IdLinks } from "@/shared/components/list-columns";
import { ListScreen } from "@/shared/components/list-screen";
import type { TableColumn } from "@/shared/components/table";
import { statusesOf } from "@/shared/core/kinds";
import { type Item, type RecordIndex, refsOf, titleOf } from "@/shared/core/records";

const VIEWS = [
  { key: "board", label: "ボード" },
  { key: "table", label: "表" },
] as const;

const taskColumns = ({ index, onOpen }: { index: RecordIndex; onOpen: (id: string) => void }): TableColumn[] => {
  const common = commonColumns();
  return [
    common.id,
    common.title(),
    common.status(statusesOf("tasks")),
    common.text({ key: "task_type", label: "種類", filterable: true }),
    { key: "for", label: "進める検討事項", get: (row) => refsOf({ item: row as unknown as Item, type: "for" }), cell: (row) => <IdLinks ids={refsOf({ item: row as unknown as Item, type: "for" })} titleOf={(id) => titleOf({ index, id })} onOpen={onOpen} /> },
    common.tags,
    common.created,
    common.updated,
  ];
};

type TasksScreenProps = { drawerOpen: boolean; onCloseDrawer: () => void };

export const TasksScreen = ({ drawerOpen, onCloseDrawer }: TasksScreenProps) => (
  <ListScreen
    kind="tasks"
    views={[...VIEWS]}
    columnsOf={taskColumns}
    drawerOpen={drawerOpen}
    onCloseDrawer={onCloseDrawer}
    content={({ index, lookup, shown, filters, marks, comments, edit, onOpen, onOpenAdded, selectedId, onSelectTag, scrollRef, paging, sort, favorites, onToggleFavorite, favoritesDisabled }) => (
      <Board
        scrollRef={scrollRef}
        paging={paging}
        columns={boardColumns({ items: shown, statuses: statusesOf("tasks"), statusFilter: filters["status"] ?? [] })}
        sort={sort}
        emptyText="タスクはありません。"
        added={addedCards({ edit, statuses: statusesOf("tasks") })}
        selectedId={selectedId}
        onOpen={({ id }) => { onOpen(id); }}
        onOpenAdded={onOpenAdded}
        card={({ item }) => <ItemCard key={item.id} index={index} lookup={lookup} item={item} meta={[item.task_type]} links={refsOf({ item, type: "for" })} marks={marks} comments={comments} edit={edit} onSelectTag={onSelectTag} favorite={{ on: favorites.has(item.id), onToggle: () => { onToggleFavorite(item.id); }, disabled: favoritesDisabled }} />}
      />
    )}
  />
);
