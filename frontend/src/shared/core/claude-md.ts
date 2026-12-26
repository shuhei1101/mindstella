// セッションに適用される CLAUDE.md の一覧の構造と、URL・コメントの向け先の値との変換
import { CLAUDE_MD_TARGET_PREFIX, targetLabel, WORKSPACE_RULE_TARGET } from "@/shared/core/edits";

/** 適用範囲（端末の管理者・ユーザー・上のフォルダ・ワークスペース） */
export type ClaudeMdScope = "managed" | "user" | "ancestor" | "workspace";

/** 適用される CLAUDE.md の 1 件 */
export type ClaudeMdFile = {
  /** 一覧の中で一意の値。絶対パスを含まない */
  id: string;
  scope: ClaudeMdScope;
  /** 絶対パス */
  path: string;
  /** シンボリックリンクの実体の絶対パス。リンクでなければ null */
  real_path: string | null;
  /** `@` で取り込んだファイルの `id`。取り込みでなければ null */
  imported_by: string | null;
  /** 参照できるか（`missing` は、ワークスペースの直下のまだ無い CLAUDE.local.md だけが持つ） */
  status: "ok" | "missing" | "unreadable";
  /** 参照できない理由。参照できる場合は null */
  reason: string | null;
};

/** ワークスペースの直下の CLAUDE.local.md の `id`（画面から編集できるただ 1 つのファイル） */
export const LOCAL_CLAUDE_MD_ID = "local";

/** 適用範囲の並び（読み込みの順）と表示名 */
export const CLAUDE_MD_SCOPES = [
  { key: "managed", label: "端末の管理者" },
  { key: "user", label: "ユーザー" },
  { key: "ancestor", label: "上のフォルダ" },
  { key: "workspace", label: "ワークスペース" },
] as const satisfies readonly { key: ClaudeMdScope; label: string }[];

/** ファイルへ向けるコメント・編集の向け先 */
export const claudeMdTarget = (id: string): string => (id === LOCAL_CLAUDE_MD_ID ? WORKSPACE_RULE_TARGET : `${CLAUDE_MD_TARGET_PREFIX}${id}`);

/** コメント・編集の向け先が CLAUDE.md なら、そのファイルの `id`。ほかの向け先は null */
export const claudeMdIdOf = (target: string | null): string | null => {
  if (target === WORKSPACE_RULE_TARGET) return LOCAL_CLAUDE_MD_ID;
  return target?.startsWith(CLAUDE_MD_TARGET_PREFIX) === true ? target.slice(CLAUDE_MD_TARGET_PREFIX.length) : null;
};

/** 絶対パスを、フォルダ（末尾の `/` を含む）とファイル名に分ける */
export const splitPath = (path: string): { folder: string; name: string } => {
  const at = path.lastIndexOf("/") + 1;
  return { folder: path.slice(0, at), name: path.slice(at) };
};

/** コメントの向け先のファイル。CLAUDE.md へ向けていないか、一覧に無ければ undefined */
const fileOfTarget = ({ files, target }: { files: readonly ClaudeMdFile[]; target: string }): ClaudeMdFile | undefined => {
  const id = claudeMdIdOf(target);
  return id === null ? undefined : files.find((one) => one.id === id);
};

/** コメントの向け先に出す名前。CLAUDE.md は実際のファイル名、項目は ID */
export const targetNameOf = ({ files, target }: { files: readonly ClaudeMdFile[]; target: string }): string => {
  const file = fileOfTarget({ files, target });
  return file === undefined ? targetLabel(target) : splitPath(file.path).name;
};

/** 名前が同じファイルを見分けるために、向け先の名前の後ろに出す直上のフォルダの名前。直下の CLAUDE.local.md は 1 件だけのため出さない */
export const targetFolderOf = ({ files, target }: { files: readonly ClaudeMdFile[]; target: string }): string | null => {
  const file = fileOfTarget({ files, target });
  if (file === undefined || file.id === LOCAL_CLAUDE_MD_ID) return null;
  return file.path.split("/").at(-2) ?? null;
};

/** 一覧に並べる 1 行 */
export type ClaudeMdRow = { file: ClaudeMdFile; /** 取り込みの深さ。取り込みでなければ 0 */ depth: number };

/** 適用範囲ごとの行。取り込んだファイルは取り込み元のすぐ下に並べる */
export const claudeMdSections = (files: readonly ClaudeMdFile[]): { key: ClaudeMdScope; label: string; rows: ClaudeMdRow[] }[] => {
  const rowsOf = ({ file, depth }: ClaudeMdRow): ClaudeMdRow[] => [
    { file, depth },
    ...files.filter((one) => one.imported_by === file.id).flatMap((one) => rowsOf({ file: one, depth: depth + 1 })),
  ];
  return CLAUDE_MD_SCOPES.map(({ key, label }) => ({
    key,
    label,
    rows: files.filter((file) => file.scope === key && file.imported_by === null).flatMap((file) => rowsOf({ file, depth: 0 })),
  })).filter(({ rows }) => rows.length > 0);
};

/** 適用されているファイルの件数（まだ無いファイルを除く） */
export const appliedCount = (files: readonly ClaudeMdFile[]): number => files.filter((file) => file.status !== "missing").length;
