// 適用されている CLAUDE.md の一覧から、画面の並び・コピーするパス・コメントと編集の向け先の表示を求める
import type { ClaudeMdFile, ClaudeMdFileScope } from "@/shared/api/generated/model";
import { RULES, targetLabel, type RuleKey } from "@/shared/core/edits";

/** ワークスペースの直下の CLAUDE.local.md の `id` */
export const LOCAL_CLAUDE_MD_ID = "local" satisfies RuleKey;

/** ワークスペースの直下の CLAUDE.md の `id` */
export const WORKSPACE_CLAUDE_MD_ID = "workspace" satisfies RuleKey;

/** 適用範囲の並び（作業フォルダに近い順）と表示名 */
export const CLAUDE_MD_SCOPES = [
  { key: "workspace", label: "ワークスペース" },
  { key: "ancestor", label: "上のフォルダ" },
  { key: "user", label: "ユーザー" },
  { key: "managed", label: "端末の管理者" },
] as const satisfies readonly { key: ClaudeMdFileScope; label: string }[];

/** 一覧の `id` がワークスペースの直下の 2 つのファイルを指すか */
const isRuleKey = (id: string): id is RuleKey => Object.hasOwn(RULES, id);

/** 参照できない理由の文。一覧の行とペインが共有する */
export const UNREADABLE_TEXTS = {
  broken_link: "リンク先のファイルがありません。",
  permission: "ファイルを参照する権限がありません。",
  not_utf8: "文字コードが UTF-8 ではないため、読み込めません。",
  not_file: "通常のファイルではないため、読み込めません。",
} as const satisfies Record<NonNullable<ClaudeMdFile["reason"]>, string>;

/** 詳細の履歴に記録する値。直下の 2 つは向け先の値、ほかは `id` にして、パスを履歴に残さない */
export const claudeMdTrailEntry = (id: string): string => (isRuleKey(id) ? RULES[id].target : `rule:${id}`);

/** コメント・編集の向け先のファイル。一覧に無いか、CLAUDE.md の向け先でなければ undefined */
export const claudeMdFileOf = ({ files, target }: { files: readonly ClaudeMdFile[]; target: string | null }): ClaudeMdFile | undefined => files.find((file) => file.target === target);

/** 絶対パスを、フォルダ（末尾の `/` を含む）とファイル名に分ける */
export const splitPath = (path: string): { folder: string; name: string } => {
  const at = path.lastIndexOf("/") + 1;
  return { folder: path.slice(0, at), name: path.slice(at) };
};

/** コメントの向け先に出す名前。CLAUDE.md は実際のファイル名、項目は ID */
export const targetNameOf = ({ files, target }: { files: readonly ClaudeMdFile[]; target: string }): string => {
  const file = claudeMdFileOf({ files, target });
  return file === undefined ? targetLabel(target) : splitPath(file.path).name;
};

/** 名前が同じファイルを見分けるために、向け先の名前の後ろに出す直上のフォルダの名前。直下の CLAUDE.local.md は 1 件だけのため出さない */
export const targetFolderOf = ({ files, target }: { files: readonly ClaudeMdFile[]; target: string }): string | null => {
  const file = claudeMdFileOf({ files, target });
  if (file === undefined || file.id === LOCAL_CLAUDE_MD_ID) return null;
  return file.path.split("/").at(-2) ?? null;
};

/** 向け先の CLAUDE.md の適用範囲の表示名。一覧に無ければ null */
export const targetScopeOf = ({ files, target }: { files: readonly ClaudeMdFile[]; target: string }): string | null => {
  const file = claudeMdFileOf({ files, target });
  return CLAUDE_MD_SCOPES.find((scope) => scope.key === file?.scope)?.label ?? null;
};

/** 一覧に並べる 1 行 */
export type ClaudeMdRow = { file: ClaudeMdFile; /** 取り込みの深さ。取り込みでなければ 0 */ depth: number };

/** 適用範囲ごとの行。読み込みの順で受けた一覧を逆にし、作業フォルダに近いファイルを上に並べる。取り込んだファイルは取り込み元のすぐ下に、取り込みの順に並べる */
export const claudeMdSections = (files: readonly ClaudeMdFile[]): { key: ClaudeMdFileScope; label: string; rows: ClaudeMdRow[] }[] => {
  const rowsOf = ({ file, depth }: ClaudeMdRow): ClaudeMdRow[] => [
    { file, depth },
    ...files.filter((one) => one.imported_by === file.id).flatMap((one) => rowsOf({ file: one, depth: depth + 1 })),
  ];
  return CLAUDE_MD_SCOPES.map(({ key, label }) => ({
    key,
    label,
    rows: files.filter((file) => file.scope === key && file.imported_by === null).reverse().flatMap((file) => rowsOf({ file, depth: 0 })),
  })).filter(({ rows }) => rows.length > 0);
};

/** 「パスをコピー」でコピーするパス。リンクは実体のパス、まだ無い CLAUDE.local.md は作成する場所のパス。配置されていない CLAUDE.md は null */
export const copyPathOf = (file: ClaudeMdFile): string | null => {
  if (file.status === "missing" && file.id !== LOCAL_CLAUDE_MD_ID) return null;
  return file.real_path ?? file.path;
};

/** 適用されているファイルの件数（まだ無いファイルを除く） */
export const appliedCount = (files: readonly ClaudeMdFile[]): number => files.filter((file) => file.status !== "missing").length;
