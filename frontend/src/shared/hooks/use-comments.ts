// レビュー中の書き込みを溜める・書き換える・削除する・まとめて送信する mutation と、下書きの保存
import { useMutation, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { addComment, removeComment, saveDraft, sendComments, updateComment } from "@/shared/api/generated/preview";
import type { CommentInput, DraftInput, RemovedComment, SendReply } from "@/shared/api/generated/model";
import { commentsQuery, threadsQuery } from "@/shared/hooks/preview-queries";
import { SESSION_QUERY_KEY } from "@/shared/hooks/use-session-status";
import { discardReviewVoice } from "@/shared/stores/voice-store";

/** 入力が止まってから下書きを保存するまでのミリ秒 */
const DRAFT_SAVE_DELAY_MS = 500;

/** 下書きの向けた先のキー（項目・箇所・スレッドの組） */
const draftKey = ({ target, loc, thread }: Pick<DraftInput, "target" | "loc" | "thread">): string => JSON.stringify([target ?? null, loc ?? null, thread ?? null]);

/** 向けた先ごとの、予約した下書きの保存 */
const draftTimers = new Map<string, number>();

/** 読み込み済みの下書きを、保存する中身に置き換える。書き換えの通知を待たずに、同じ向けた先の入力欄を開き直したときに表示する */
const cacheDraft = ({ queryClient, draft }: { queryClient: QueryClient; draft: DraftInput }): void => {
  queryClient.setQueryData(commentsQuery().queryKey, (current) => {
    if (current?.status !== 200) return current;
    const { drafts = [] } = current.data as { drafts?: DraftInput[] };
    const others = drafts.filter((one) => draftKey(one) !== draftKey(draft));
    return { ...current, data: { ...current.data, drafts: draft.body === "" ? others : [...others, draft] } };
  });
};

/** 下書きを送信する。保てなかったときは画面に出さない（入力欄の中身は残り、次の入力か溜めたときに再送信する） */
const sendDraft = ({ queryClient, draft }: { queryClient: QueryClient; draft: DraftInput }): void => {
  cacheDraft({ queryClient, draft });
  saveDraft(draft).catch(() => undefined);
};

/** 予約した下書きの保存を取り消す */
const cancelDraft = (key: string): void => {
  window.clearTimeout(draftTimers.get(key));
  draftTimers.delete(key);
};

/** 書き込みを溜め、レビュー中の書き込みを再読み込みする。溜めた向けた先の予約した下書きの保存は取り消す（サーバーがその下書きを削除するため。案の選択は下書きを削除しない） */
export const useAddComment = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: CommentInput) => {
      if (input.choice === undefined) cancelDraft(draftKey(input));
      return (await addComment(input)).data;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: commentsQuery().queryKey }),
  });
};

/** 書き込みの本文か案の選択の記号を書き換えるか箇所を解除し、再読み込みする */
export const useUpdateComment = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, ...patch }: { id: string; body?: string; loc?: null; choice?: { key: string } }) => (await updateComment(id, patch)).data,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: commentsQuery().queryKey }),
  });
};

/** 書き込みを削除し、「元に戻す」のために削除した中身を返却する。その書き込みの修正の入力の録音と結果は、再読み込みを待たずに捨てる */
export const useRemoveComment = () => {
  const queryClient = useQueryClient();
  return useMutation<RemovedComment, Error, string>({
    mutationFn: async (id) => (await removeComment(id)).data as RemovedComment,
    onSuccess: (_removed, id) => {
      discardReviewVoice([id]);
      return queryClient.invalidateQueries({ queryKey: commentsQuery().queryKey });
    },
  });
};

/** チェックした書き込みをまとめて送信し、送信した書き込みの修正の入力の録音と結果を捨てて、レビュー中の書き込みとスレッドを再読み込みする。409 の `stale` は AppError の `body` で受ける */
export const useSendComments = () => {
  const queryClient = useQueryClient();
  return useMutation<SendReply, Error, string[]>({
    mutationFn: async (ids) => (await sendComments({ ids })).data as SendReply,
    onSuccess: async (_reply, ids) => {
      discardReviewVoice(ids);
      // 送信の後は MindStella のセッションの状態も再取得する（再起動の途中に送信したコメントの件数）
      await Promise.all([queryClient.invalidateQueries({ queryKey: commentsQuery().queryKey }), queryClient.invalidateQueries({ queryKey: threadsQuery().queryKey }), queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY })]);
    },
  });
};

/** 下書きの保存を予約する関数（入力が止まって 500ms 後に `PUT /api/drafts`。向けた先ごとに待ちを分ける）。入力欄を離れたときは `now` を真にしてすぐ送信する */
export const useSaveDraft = () => {
  const queryClient = useQueryClient();
  return useCallback(({ draft, now = false }: { draft: DraftInput; now?: boolean }) => {
    const key = draftKey(draft);
    cancelDraft(key);
    if (now) {
      sendDraft({ queryClient, draft });
      return;
    }
    draftTimers.set(
      key,
      window.setTimeout(() => {
        draftTimers.delete(key);
        sendDraft({ queryClient, draft });
      }, DRAFT_SAVE_DELAY_MS),
    );
  }, [queryClient]);
};
