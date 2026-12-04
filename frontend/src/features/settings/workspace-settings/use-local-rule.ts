// 設定の画面の「ローカルルール」の区画へ指定する、CLAUDE.md の本文・保存待ちの本文・書き込めない理由と、溜める・取り消す依頼
import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/shared/adapters/api-client";
import { LOCAL_RULE_TARGET } from "@/shared/core/edits";
import { useAddEdit, useCancelEdit } from "@/shared/hooks/use-edits";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

/** ローカルルールの応答。CLAUDE.md が無ければ `content` は null */
export type LocalRuleReply = { content: string | null };

const LOCAL_RULE_URL = "/api/local-rule";
const LOCAL_RULE_QUERY_KEY = ["local-rule"] as const;

export const useLocalRule = () => {
  const query = useQuery({
    queryKey: LOCAL_RULE_QUERY_KEY,
    queryFn: async () => (await apiClient<{ data: LocalRuleReply }>(LOCAL_RULE_URL)).data,
  });
  const { edits } = useRecords();
  const blocked = useEditSessionStore((state) => state.blocked);
  const add = useAddEdit();
  const cancel = useCancelEdit();
  // 保存待ちのローカルルールの編集は 1 件だけ持つ（もう一度溜めると置き換わる）
  const staged = edits.find((edit) => edit.target === LOCAL_RULE_TARGET) ?? null;
  const refused = staged === null ? undefined : blocked.find((entry) => entry.id === staged.id);
  return {
    loaded: query.data !== undefined,
    failed: query.isError,
    content: query.data?.content ?? null,
    staged: typeof staged?.value === "string" ? staged.value : null,
    blocked: refused?.detail ?? null,
    staging: add.isPending,
    onStage: (text: string, done: () => void) => { add.mutate({ op: "set", target: LOCAL_RULE_TARGET, key: "body", value: text }, { onSuccess: done }); },
    onDiscard: () => { if (staged !== null) cancel.mutate(staged.id); },
  };
};
