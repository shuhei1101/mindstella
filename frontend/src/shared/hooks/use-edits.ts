// 保存待ちの編集を溜める・取り消す・まとめて保存する mutation
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { addEdit, cancelEdit, saveEdits } from "@/shared/api/generated/preview";
import type { EditInput } from "@/shared/api/generated/model";
import { AppError } from "@/shared/core/app-error";
import type { BlockedEdit } from "@/shared/core/edits";
import { editsQuery, invalidatePreview } from "@/shared/hooks/preview-queries";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

/** 編集を溜め、保存待ちの編集を再読み込みする */
export const useAddEdit = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: EditInput) => addEdit(input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: editsQuery().queryKey }),
  });
};

/** 編集を取り消し、保存待ちの編集を再読み込みする */
export const useCancelEdit = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => cancelEdit(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: editsQuery().queryKey }),
  });
};

/** まとめて保存した結果。書き込めない編集があれば `blocked` を返却する */
export type SaveOutcome = { blocked: BlockedEdit[] };

/** まとめて保存する。409 の `blocked` は結果として返却する。保存でパネルが除外されても通知を出すため、結果は mutation の側で store へ書き込む（引数は保存する編集の件数） */
export const useSaveEdits = () => {
  const queryClient = useQueryClient();
  return useMutation<SaveOutcome, Error, number>({
    mutationFn: async () => {
      try {
        await saveEdits();
        await invalidatePreview(queryClient);
        return { blocked: [] };
      } catch (error) {
        if (error instanceof AppError && error.statusCode === 409) {
          return { blocked: (error.body as { blocked?: BlockedEdit[] }).blocked ?? [] };
        }
        throw error;
      }
    },
    onSuccess: ({ blocked }, count) => {
      const { setBlocked, setSaved } = useEditSessionStore.getState();
      setBlocked(blocked);
      if (blocked.length === 0) setSaved(count);
    },
  });
};
