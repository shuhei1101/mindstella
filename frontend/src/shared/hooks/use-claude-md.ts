// セッションに適用される CLAUDE.md の一覧。タブの件数・一覧の画面・ペイン・コメントの向け先の名前が共有する
import { useQuery } from "@tanstack/react-query";

import { targetFolderOf, targetNameOf, type ClaudeMdFile } from "@/shared/core/claude-md";
import { isEmbedded } from "@/shared/core/embedded";
import { claudeMdListQuery } from "@/shared/hooks/preview-queries";

const NO_FILES: readonly ClaudeMdFile[] = [];

export const useClaudeMdList = () => {
  // 配る書き出しは一覧を持たない
  const query = useQuery({ ...claudeMdListQuery(), enabled: !isEmbedded() });
  // 取得した後の再取得に失敗した間は、取得済みの一覧を出し続ける。1 件も取得していない間は、再試行の応答を待つ間も失敗のままにする（失敗の表示と再試行のボタンを消さない）
  return { files: query.data?.data.files ?? NO_FILES, loaded: query.data !== undefined, failed: query.data === undefined && query.errorUpdateCount > 0, retrying: query.isFetching, retry: () => { void query.refetch(); } };
};

/** コメントの向け先の名前と、直上のフォルダの名前（出さない向け先は null）を返却する関数 */
export const useTargetNames = (): { nameOf: (target: string) => string; folderOf: (target: string) => string | null } => {
  const { files } = useClaudeMdList();
  return { nameOf: (target) => targetNameOf({ files, target }), folderOf: (target) => targetFolderOf({ files, target }) };
};
