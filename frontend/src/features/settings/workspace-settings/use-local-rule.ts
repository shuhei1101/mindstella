// 設定の画面の「ローカルルール」の区画へ指定する、CLAUDE.md の本文・保存待ちの本文・書き込めない理由と、溜める・取り消す依頼
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/shared/adapters/api-client";

/** ローカルルールの応答 */
export type LocalRuleReply = { content: string | null; staged: string | null; blocked: string | null };

const LOCAL_RULE_URL = "/api/local-rule";
const LOCAL_RULE_STAGED_URL = "/api/local-rule/staged";
const LOCAL_RULE_QUERY_KEY = ["local-rule"] as const;

export const useLocalRule = () => {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: LOCAL_RULE_QUERY_KEY,
    queryFn: async () => (await apiClient<{ data: LocalRuleReply }>(LOCAL_RULE_URL)).data,
  });
  const settle = () => queryClient.invalidateQueries({ queryKey: LOCAL_RULE_QUERY_KEY });
  const stage = useMutation({
    mutationFn: (content: string) => apiClient(LOCAL_RULE_STAGED_URL, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content }) }),
    onSettled: settle,
  });
  const discard = useMutation({
    mutationFn: () => apiClient(LOCAL_RULE_STAGED_URL, { method: "DELETE" }),
    onSettled: settle,
  });
  const data = query.data ?? null;
  return {
    loaded: data !== null,
    content: data?.content ?? null,
    staged: data?.staged ?? null,
    blocked: data?.blocked ?? null,
    onStage: (text: string) => { stage.mutate(text); },
    onDiscard: () => { discard.mutate(); },
  };
};
