// セッションに適用される CLAUDE.md の一覧。タブの件数・一覧の画面・ペイン・コメントの向け先の題名が共有する
import { useQuery } from "@tanstack/react-query";

import { claudeMdIdOf, claudeMdTitle, type ClaudeMdFile } from "@/shared/core/claude-md";
import { isEmbedded } from "@/shared/core/embedded";
import { claudeMdListQuery } from "@/shared/hooks/preview-queries";

const NO_FILES: readonly ClaudeMdFile[] = [];

export const useClaudeMdList = () => {
  // 配る書き出しは一覧を持たない
  const query = useQuery({ ...claudeMdListQuery(), enabled: !isEmbedded() });
  return { files: query.data?.data.files ?? NO_FILES, loaded: query.data !== undefined, failed: query.isError, retrying: query.isFetching, retry: () => { void query.refetch(); } };
};

/** コメントの向け先が CLAUDE.md なら題名を返却する関数。一覧に無いファイルとほかの向け先は null */
export const useClaudeMdTitles = (): ((target: string) => string | null) => {
  const { files } = useClaudeMdList();
  return (target) => {
    const id = claudeMdIdOf(target);
    const file = id === null ? undefined : files.find((one) => one.id === id);
    return file === undefined ? null : claudeMdTitle(file);
  };
};
