// 適用されている CLAUDE.md の一覧。タブの件数・一覧の画面・ペイン・コメントの向け先の名前が共有する
import { useQuery } from "@tanstack/react-query";

import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { claudeMdFileOf, targetFolderOf, targetNameOf } from "@/shared/core/claude-md";
import { isClaudeMdTarget } from "@/shared/core/edits";
import { isEmbedded } from "@/shared/core/embedded";
import { claudeMdListQuery } from "@/shared/hooks/preview-queries";

const NO_FILES: readonly ClaudeMdFile[] = [];

type ClaudeMdList = {
  /** 一覧（読み込みの順）。取得するまでは空 */
  files: readonly ClaudeMdFile[];
  /** 1 回でも取得したか */
  loaded: boolean;
  /** 1 回も取得できずに失敗したか。再試行の応答を待つ間も真のままにする */
  failed: boolean;
  /** 取得の途中か */
  retrying: boolean;
  retry: () => void;
};

export const useClaudeMdList = (): ClaudeMdList => {
  // 配る書き出しは一覧を持たない
  // 失敗した後は、画面を移っても取得し直さない（「再試行」を押せる状態のまま、フォーカスを受けられるようにする）
  const query = useQuery({ ...claudeMdListQuery(), enabled: !isEmbedded(), retryOnMount: false });
  const files = query.data?.status === 200 ? query.data.data.files : null;
  // 取得した後の再取得に失敗した間は、取得済みの一覧を出し続ける
  return { files: files ?? NO_FILES, loaded: files !== null, failed: files === null && query.errorUpdateCount > 0, retrying: query.isFetching, retry: () => { void query.refetch(); } };
};

type TargetNames = {
  /** コメントの向け先の名前（CLAUDE.md は実際のファイル名、項目は ID） */
  nameOf: (target: string) => string;
  /** 向け先の CLAUDE.md の直上のフォルダの名前。出さない向け先は null */
  folderOf: (target: string) => string | null;
  /** 向け先を開けるか（一覧に無い CLAUDE.md は開けない） */
  canOpen: (target: string) => boolean;
};

export const useTargetNames = (): TargetNames => {
  const { files } = useClaudeMdList();
  return {
    nameOf: (target) => targetNameOf({ files, target }),
    folderOf: (target) => targetFolderOf({ files, target }),
    canOpen: (target) => !isClaudeMdTarget(target) || claudeMdFileOf({ files, target }) !== undefined,
  };
};
