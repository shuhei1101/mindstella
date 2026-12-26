// 右のペインに開いた CLAUDE.md の、一覧の行・本文・保存待ちの本文・書き込めない理由と、溜める・取り消す依頼
import { useQuery } from "@tanstack/react-query";

import { claudeMdTarget, type ClaudeMdFile } from "@/shared/core/claude-md";
import { claudeMdBodyQuery } from "@/shared/hooks/preview-queries";
import { useClaudeMdList } from "@/shared/hooks/use-claude-md";
import { useAddEdit, useCancelEdit } from "@/shared/hooks/use-edits";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

export const useWorkspaceRule = (id: string) => {
  const list = useClaudeMdList();
  const file: ClaudeMdFile | null = list.files.find((one) => one.id === id) ?? null;
  const target = claudeMdTarget(id);
  const query = useQuery({ ...claudeMdBodyQuery(id), enabled: file?.status === "ok" });
  const { edits } = useRecords();
  const blocked = useEditSessionStore((state) => state.blocked);
  const add = useAddEdit();
  const cancel = useCancelEdit();
  // 保存待ちの編集は 1 件だけ持つ（もう一度溜めると置き換わる）
  const staged = edits.find((edit) => edit.target === target) ?? null;
  const refused = staged === null ? undefined : blocked.find((entry) => entry.id === staged.id);
  return {
    file,
    target,
    /** 画面から編集できるか */
    editable: file !== null && file.writable && file.status !== "unreadable",
    /** 一覧に無いファイルを指しているか（開いた後に削除された・URL の値が一覧に無い） */
    notFound: list.loaded && file === null,
    /** 一覧と本文を読み込み終えたか */
    loaded: file !== null && (file.status !== "ok" || query.data !== undefined),
    failed: list.failed || (file?.status === "ok" && query.isLoadingError),
    content: file?.status === "ok" ? (query.data?.data.content ?? null) : null,
    staged: typeof staged?.value === "string" ? staged.value : null,
    blocked: refused?.detail ?? null,
    staging: add.isPending,
    onStage: ({ text, done }: { text: string; done: () => void }) => { add.mutate({ op: "set", target, key: "body", value: text }, { onSuccess: done }); },
    onDiscard: () => { if (staged !== null) cancel.mutate(staged.id); },
  };
};
