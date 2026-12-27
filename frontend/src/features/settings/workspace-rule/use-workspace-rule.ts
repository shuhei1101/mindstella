// ルールのペインへ引き渡す、1 つのルールの本文・状態・保存待ちの本文・書き込めない理由と、溜める・取り消す依頼
import { useQuery } from "@tanstack/react-query";

import type { RuleReply } from "@/shared/api/generated/model";
import { LOCAL_RULE_TARGET, RULES, type RuleKey } from "@/shared/core/edits";
import { ruleQuery } from "@/shared/hooks/preview-queries";
import { useAddEdit, useCancelEdit } from "@/shared/hooks/use-edits";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

/** コピーのボタンがコピーするパス。ワークスペースルールは、リンクなら向き先を返却し、配置されていなければ無い */
const copyPathOf = ({ rule, reply }: { rule: RuleKey; reply: RuleReply }): string | null => {
  if (rule === "local") return reply.path;
  return reply.state === "missing" ? null : (reply.link_to ?? reply.path);
};

export const useWorkspaceRule = (rule: RuleKey) => {
  const query = useQuery(ruleQuery(rule));
  const { edits } = useRecords();
  const blocked = useEditSessionStore((state) => state.blocked);
  const add = useAddEdit();
  const cancel = useCancelEdit();
  // 保存待ちのルールの編集は 1 件だけ持つ（もう一度溜めると置き換わる）
  const staged = edits.find((edit) => edit.target === RULES[rule].target) ?? null;
  const refused = staged === null ? undefined : blocked.find((entry) => entry.id === staged.id);
  const reply = query.data?.status === 200 ? query.data.data : null;
  return {
    loaded: query.data !== undefined,
    failed: query.isError,
    content: reply?.content ?? null,
    state: reply?.state ?? null,
    linkTo: reply?.link_to ?? null,
    copyPath: reply === null ? null : copyPathOf({ rule, reply }),
    staged: typeof staged?.value === "string" ? staged.value : null,
    blocked: refused?.detail ?? null,
    staging: add.isPending,
    onStage: ({ text, done }: { text: string; done: () => void }) => { add.mutate({ op: "set", target: LOCAL_RULE_TARGET, key: "body", value: text }, { onSuccess: done }); },
    onDiscard: () => { if (staged !== null) cancel.mutate(staged.id); },
  };
};
