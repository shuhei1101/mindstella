// 設定の画面の「ワークスペースルール」の区画へ指定する、CLAUDE.md の本文・絶対パス・保存待ちの本文・書き込めない理由と、溜める・取り消す依頼
import { useQuery } from "@tanstack/react-query";

import { LOCAL_RULE_TARGET, WORKSPACE_RULE_TARGET } from "@/shared/core/edits";
import { workspaceRuleQuery } from "@/shared/hooks/preview-queries";
import { useAddEdit, useCancelEdit } from "@/shared/hooks/use-edits";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

/** ペインに表示するルール（`local` はローカルルール、`workspace` はワークスペースルール） */
export type RuleKey = "local" | "workspace";

/** ルール 1 つの本文・絶対パスと、ワークスペースルールが原本へのリンクでない場合の状態 */
type RuleReply = { content: string | null; path: string | null; state?: "linked" | "missing" | "file" | "broken" };

/** URL の `rule` から、ペインで表示するルールを求める。`rule=1` の前の表示は null */
export const ruleKeyOf = (value: string | undefined): RuleKey | null => (value === "local" || value === "workspace" ? value : null);

/** `rule` が null の場合は、`rule=1` の前の表示（CLAUDE.md のみ） */
export const useWorkspaceRule = (rule: RuleKey | null = null) => {
  const query = useQuery(workspaceRuleQuery());
  const { edits } = useRecords();
  const blocked = useEditSessionStore((state) => state.blocked);
  const add = useAddEdit();
  const cancel = useCancelEdit();
  // 保存待ちのワークスペースルールの編集は 1 件だけ持つ（もう一度溜めると置き換わる）
  const target = rule === "local" ? LOCAL_RULE_TARGET : WORKSPACE_RULE_TARGET;
  const staged = edits.find((edit) => edit.target === target) ?? null;
  const refused = staged === null ? undefined : blocked.find((entry) => entry.id === staged.id);
  const reply = query.data?.status === 200 ? (query.data.data as RuleReply & { rules?: Record<RuleKey, RuleReply> }) : null;
  const shown = rule === null ? reply : (reply?.rules?.[rule] ?? null);
  return {
    target,
    state: shown?.state ?? "linked",
    loaded: query.data !== undefined,
    failed: query.isError,
    content: shown?.content ?? null,
    path: shown?.path ?? null,
    staged: typeof staged?.value === "string" ? staged.value : null,
    blocked: refused?.detail ?? null,
    staging: add.isPending,
    onStage: ({ text, done }: { text: string; done: () => void }) => { add.mutate({ op: "set", target, key: "body", value: text }, { onSuccess: done }); },
    onDiscard: () => { if (staged !== null) cancel.mutate(staged.id); },
  };
};
