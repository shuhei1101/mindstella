// 調査・用語集・メモ・会話ログの画面（画面設計『記録の表.tsx』）。種類ごとの列を持つ表だけを出す
import { commonColumns, IdLinks, rowTexts } from "@/shared/components/list-columns";
import { ListScreen } from "@/shared/components/list-screen";
import type { TableColumn } from "@/shared/components/table";
import { TagList } from "@/shared/components/tag-list";
import { KIND_SPECS } from "@/shared/core/kinds";
import { titleOf, type RecordIndex, refsOf, type Item } from "@/shared/core/records";

/** 表だけを持つ画面の種類 */
export type RecordKind = "research" | "terms" | "notes" | "logs";

const recordColumns = (kind: RecordKind) => (index: RecordIndex, onOpen: (id: string) => void): TableColumn[] => {
  const common = commonColumns();
  const related = (label: string): TableColumn => ({ key: "related", label, get: (row) => refsOf(row as unknown as Item, "see_also"), cell: (row) => <IdLinks ids={refsOf(row as unknown as Item, "see_also")} titleOf={(id) => titleOf(index, id)} onOpen={onOpen} /> });
  // 経緯の種類は、関係の列にその項目が更新した項目を出す
  const relatedLabel = KIND_SPECS[kind].view.provenance ? "更新した項目" : "関連";
  const list = (key: string, label: string): TableColumn => ({ key, label, get: (row) => rowTexts(row, key), cell: (row) => <TagList values={rowTexts(row, key)} /> });
  const columnsOf: Record<RecordKind, TableColumn[]> = {
    research: [common.id, common.title(), common.text("question", "問い"), common.text("conclusion", "結論"), common.text("confidence", "確度", { filterable: true, order: ["高", "中", "低"] }), common.tags, common.created, common.updated],
    terms: [common.id, common.title("用語"), common.text("meaning", "意味"), list("aliases", "別名"), list("avoid", "使わない表記"), common.tags, common.created, common.updated],
    notes: [common.id, common.title(), common.text("content", "内容"), common.tags, related(relatedLabel), common.created, common.updated],
    logs: [common.id, common.text("date", "日付"), common.title(), common.tags, related(relatedLabel), common.created, common.updated],
  };
  return columnsOf[kind];
};

type RecordsScreenProps = { kind: RecordKind; drawerOpen: boolean; onCloseDrawer: () => void };

export const RecordsScreen = ({ kind, drawerOpen, onCloseDrawer }: RecordsScreenProps) => <ListScreen kind={kind} views={null} columnsOf={recordColumns(kind)} drawerOpen={drawerOpen} onCloseDrawer={onCloseDrawer} />;
