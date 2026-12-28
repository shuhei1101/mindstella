// 記録に保存待ちの編集を重ねた索引を読み込む
import { useQuery } from "@tanstack/react-query";

import { setMdmarkSettings } from "@/shared/adapters/libraries";
import { applyEdits, type PendingEdit } from "@/shared/core/edits";
import { buildIndex, type MindmapData, type RecordIndex } from "@/shared/core/records";
import { editsQuery, recordsQuery } from "@/shared/hooks/preview-queries";
import { setWaitLimits } from "@/shared/core/wait-limits";

const NO_EDITS: readonly PendingEdit[] = [];

// 呼び出し元の部品ごとに作り直さないよう、記録と編集の同一性ごとに作った索引を全ての呼び出し元で共有する
const rawIndexes = new WeakMap<MindmapData, RecordIndex>();
const editedIndexes = new WeakMap<MindmapData, WeakMap<readonly PendingEdit[], RecordIndex>>();

/** 記録の索引（作った索引があれば同じものを返却する） */
const rawIndexOf = (data: MindmapData): RecordIndex => {
  const cached = rawIndexes.get(data);
  if (cached !== undefined) return cached;
  const index = buildIndex(data);
  rawIndexes.set(data, index);
  return index;
};

/** 記録に編集を重ねた索引（作った索引があれば同じものを返却する） */
const editedIndexOf = ({ data, edits }: { data: MindmapData; edits: readonly PendingEdit[] }): RecordIndex => {
  // 編集が無ければ、記録の索引と同じ
  if (edits.length === 0) return rawIndexOf(data);
  const byEdits = editedIndexes.get(data) ?? new WeakMap<readonly PendingEdit[], RecordIndex>();
  editedIndexes.set(data, byEdits);
  const cached = byEdits.get(edits);
  if (cached !== undefined) return cached;
  const index = buildIndex(applyEdits({ data, edits }));
  byEdits.set(edits, index);
  return index;
};

/** 読み込んだ記録の状態 */
type RecordsState = {
  /** 編集を重ねた索引。読み込めていなければ null */
  index: RecordIndex | null;
  /** 編集を重ねる前の索引 */
  rawIndex: RecordIndex | null;
  edits: readonly PendingEdit[];
  error: Error | null;
};

export const useRecords = (): RecordsState => {
  const records = useQuery(recordsQuery());
  const edits = useQuery(editsQuery());
  const items = (edits.data?.data as { items?: PendingEdit[] } | undefined)?.items ?? NO_EDITS;
  const data = records.data?.status === 200 ? (records.data.data as unknown as MindmapData) : null;
  // 本文を描く部品が mdmark を読み込み始める前に、サーバーが解決した ref と map と、待ちの上限を引き渡す（何度渡しても同じ値になる）
  if (data !== null) {
    setMdmarkSettings({ settings: data.settings.mdmark, ref: data.mdmark_ref });
    setWaitLimits(data.timeouts);
  }
  // 索引の同一性で本文を描き直すので、記録と編集が変わったときだけ作り直す
  const index = data === null ? null : editedIndexOf({ data, edits: items });
  const rawIndex = data === null ? null : rawIndexOf(data);
  return { index, rawIndex, edits: items, error: records.error as Error | null };
};
