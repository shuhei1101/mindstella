// ワークスペースの既定の書き換えの mutation
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { putConfigDisplay } from "@/shared/api/generated/preview";
import type { DisplayInput, DisplayReplyDisplay } from "@/shared/api/generated/model";
import { recordsQuery } from "@/shared/hooks/preview-queries";
import { cancelDisplaySave, expectDisplaySave } from "@/shared/stores/display-notice-store";

/** 確認した目と表示する種類をワークスペースの既定にし、記録を再読み込みする。書き込んだ後の `display` を返却する。再読み込みした記録で自分の既定を通知しないよう、送信する前に値を記録する */
export const useSaveDisplayDefault = () => {
  const queryClient = useQueryClient();
  return useMutation<DisplayReplyDisplay, Error, DisplayInput>({
    mutationFn: async (input) => ((await putConfigDisplay(input)).data as { display: DisplayReplyDisplay }).display,
    onMutate: (input) => { expectDisplaySave(input); },
    onError: () => { cancelDisplaySave(); },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: recordsQuery().queryKey }),
  });
};
