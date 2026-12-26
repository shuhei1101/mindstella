// 設定の画面の「ワークスペースルール」の区画へ指定する、CLAUDE.md の本文・絶対パス・保存待ちの本文・書き込めない理由と、溜める・取り消す依頼
import { useQuery } from "@tanstack/react-query";

import { WORKSPACE_RULE_TARGET } from "@/shared/core/edits";
import { workspaceRuleQuery } from "@/shared/hooks/preview-queries";
import { useAddEdit, useCancelEdit } from "@/shared/hooks/use-edits";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

export const useWorkspaceRule = () => {
  const query = useQuery(workspaceRuleQuery());
  const { edits } = useRecords();
  const blocked = useEditSessionStore((state) => state.blocked);
  const add = useAddEdit();
  const cancel = useCancelEdit();
  // 保存待ちのワークスペースルールの編集は 1 件だけ持つ（もう一度溜めると置き換わる）
  const staged = edits.find((edit) => edit.target === WORKSPACE_RULE_TARGET) ?? null;
  const refused = staged === null ? undefined : blocked.find((entry) => entry.id === staged.id);
  return {
    loaded: query.data !== undefined,
    failed: query.isError,
    content: query.data?.status === 200 ? query.data.data.content : null,
    path: query.data?.status === 200 ? query.data.data.path : null,
    staged: typeof staged?.value === "string" ? staged.value : null,
    blocked: refused?.detail ?? null,
    staging: add.isPending,
    onStage: ({ text, done }: { text: string; done: () => void }) => { add.mutate({ op: "set", target: WORKSPACE_RULE_TARGET, key: "body", value: text }, { onSuccess: done }); },
    onDiscard: () => { if (staged !== null) cancel.mutate(staged.id); },
  };
};
