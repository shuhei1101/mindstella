// 適用される CLAUDE.md の一覧と本文の固定のデータと、それを返却する MSW の handler（Storybook・Vitest で共有する）
import { http, HttpResponse, type HttpHandler } from "msw";

import type { ClaudeMdFile } from "@/shared/api/generated/model";

/** ワークスペースの直下の CLAUDE.local.md（ローカルルール）の本文 */
export const LOCAL_CLAUDE_MD = `# ローカルルール

| 区分 | ルール | 削除条件 |
| --- | --- | --- |
| 図 | 図は左から右へ描く | 資料が完成した |
| 資料 | 出典の無い数字は資料に入れない | - |
`;

const WORKSPACES = "/home/u/.local/share/aituber/workspaces";
const ORIGINALS = "/home/u/repo/aituber/.claude/worktrees/develop/content/node-docs/claude-md";

/** 一覧の `id` に対する向け先。直下の 2 つのほかは、実体のパスを持つ */
const targetOf = ({ id, path, real_path = null }: Pick<ClaudeMdFile, "id" | "path"> & Partial<ClaudeMdFile>): string =>
  ({ local: "local-rule", workspace: "workspace-rule" })[id] ?? `claude-md:${real_path ?? path}`;

/** 一覧の 1 件。省いた値は、参照も編集もできる通常のファイルにする */
export const claudeMdFileOf = (file: Pick<ClaudeMdFile, "id" | "scope" | "path"> & Partial<ClaudeMdFile>): ClaudeMdFile => ({ target: targetOf(file), real_path: null, imported_by: null, status: "ok", reason: null, writable: true, outside_workspace: file.scope !== "workspace", git_tracked: false, shared_original: false, ...file });

/** 動画作成のワークスペースの CLAUDE.local.md */
const LOCAL = claudeMdFileOf({ id: "local", scope: "workspace", path: `${WORKSPACES}/video_creation/ws-12/CLAUDE.local.md` });

/** 動画作成のワークスペースに適用されるファイル（読み込みの順） */
export const CLAUDE_MD_FILES: readonly ClaudeMdFile[] = [
  claudeMdFileOf({ id: "user", scope: "user", path: "/home/u/.claude-sub/CLAUDE.md", real_path: "/home/u/.claude/CLAUDE.md" }),
  claudeMdFileOf({ id: "home", scope: "ancestor", path: "/home/u/CLAUDE.md" }),
  claudeMdFileOf({ id: "production", scope: "ancestor", path: `${WORKSPACES}/CLAUDE.md`, real_path: `${ORIGINALS}/production.md`, git_tracked: true }),
  claudeMdFileOf({ id: "video", scope: "ancestor", path: `${WORKSPACES}/video_creation/CLAUDE.md`, real_path: `${ORIGINALS}/video-creation.md`, git_tracked: true }),
  claudeMdFileOf({ id: "workspace", scope: "workspace", path: `${WORKSPACES}/video_creation/ws-12/CLAUDE.md`, real_path: "/home/u/repo/mindstella/.claude/worktrees/develop/plugins/mindstella/content/workspace-rules.md", outside_workspace: true, git_tracked: true, shared_original: true }),
  LOCAL,
];

/** CLAUDE.local.md が 2 階層のファイルを取り込んでいる */
export const CLAUDE_MD_IMPORTS: readonly ClaudeMdFile[] = [
  ...CLAUDE_MD_FILES,
  claudeMdFileOf({ id: "import-a", scope: "workspace", path: `${WORKSPACES}/video_creation/ws-12/docs/script-rules.md`, imported_by: "local" }),
  claudeMdFileOf({ id: "import-b", scope: "workspace", path: `${WORKSPACES}/video_creation/ws-12/docs/words.md`, imported_by: "import-a" }),
];

/** CLAUDE.local.md が、ワークスペースの外のファイルを取り込んでいる */
export const CLAUDE_MD_OUTSIDE_IMPORT: readonly ClaudeMdFile[] = [...CLAUDE_MD_FILES, claudeMdFileOf({ id: "import-outside", scope: "workspace", path: "/home/u/rules/writing.md", imported_by: "local", outside_workspace: true })];

/** CLAUDE.local.md がまだ無い */
export const CLAUDE_MD_MISSING: readonly ClaudeMdFile[] = CLAUDE_MD_FILES.map((file) => (file.id === "local" ? { ...file, status: "missing" } : file));

/** 原本を指すリンクでない、ワークスペースの直下の CLAUDE.md */
const PLAIN_WORKSPACE = claudeMdFileOf({ id: "workspace", scope: "workspace", path: `${WORKSPACES}/video_creation/ws-12/CLAUDE.md` });

/** 直下の CLAUDE.md だけを `file` に替えた一覧 */
const withWorkspaceFile = (file: ClaudeMdFile): readonly ClaudeMdFile[] => CLAUDE_MD_FILES.map((one) => (one.id === file.id ? file : one));

/** 直下の CLAUDE.md が配置されていない */
export const CLAUDE_MD_NOT_PLACED = withWorkspaceFile({ ...PLAIN_WORKSPACE, status: "missing", writable: false });

/** 直下の CLAUDE.md が、利用者の記載した通常のファイル */
export const CLAUDE_MD_DETACHED = withWorkspaceFile(PLAIN_WORKSPACE);

/** 直下の CLAUDE.md が、ワークスペースの外にある、原本ではないファイルを指すリンク */
export const CLAUDE_MD_OTHER_LINK = withWorkspaceFile({ ...PLAIN_WORKSPACE, real_path: "/home/u/rules/shared.md", outside_workspace: true });

const BROKEN = { status: "unreadable", writable: false, reason: "broken_link" } as const satisfies Partial<ClaudeMdFile>;

/** 直下の CLAUDE.md のリンク先が無い。`realPath` でリンク先のパスを替える */
export const claudeMdBrokenLink = (realPath = "/home/u/repo/mindstella/plugins/mindstella/content/workspace-rules.md"): readonly ClaudeMdFile[] => withWorkspaceFile({ ...PLAIN_WORKSPACE, ...BROKEN, real_path: realPath, outside_workspace: true, shared_original: true });

/** CLAUDE.local.md のリンク先が無い */
export const CLAUDE_MD_LOCAL_BROKEN: readonly ClaudeMdFile[] = CLAUDE_MD_FILES.map((file) => (file.id === "local" ? { ...file, ...BROKEN, real_path: "/home/u/rules/local.md", outside_workspace: true } : file));

/** 適用されるファイルが 1 件も無い（まだ無い直下の 2 つのファイルの行だけを出す） */
export const CLAUDE_MD_EMPTY: readonly ClaudeMdFile[] = [{ ...PLAIN_WORKSPACE, status: "missing", writable: false }, { ...LOCAL, status: "missing" }];

/** 書き込む権限の無い、端末の管理者の CLAUDE.md を含む */
export const CLAUDE_MD_MANAGED: readonly ClaudeMdFile[] = [claudeMdFileOf({ id: "managed", scope: "managed", path: "/etc/claude-code/CLAUDE.md", writable: false }), ...CLAUDE_MD_FILES];

/** 参照できないファイルを含む */
export const CLAUDE_MD_UNREADABLE: readonly ClaudeMdFile[] = CLAUDE_MD_FILES.map((file) => {
  if (file.id === "home") return { ...file, status: "unreadable", writable: false, reason: "not_utf8" };
  if (file.id === "production") return { ...file, status: "unreadable", writable: false, reason: "broken_link" };
  if (file.id === "video") return { ...file, status: "unreadable", writable: false, reason: "permission" };
  return file;
});

/** 全ての適用範囲のファイルを、`count` 階層の上のフォルダと、`folder` の名前のフォルダに配置する */
export const claudeMdFilesOf = ({ count, folder, imports = 0 }: { count: number; folder: string; imports?: number }): ClaudeMdFile[] => {
  const folderAt = (depth: number): string => `/home/u/${Array.from({ length: depth }, (_, at) => `${folder}${String(at + 1)}`).join("/")}`;
  return [
    claudeMdFileOf({ id: "managed", scope: "managed", path: "/etc/claude-code/CLAUDE.md", writable: false }),
    claudeMdFileOf({ id: "user", scope: "user", path: "/home/u/.claude/CLAUDE.md" }),
    ...Array.from({ length: count }, (_, at) => claudeMdFileOf({ id: `ancestor-${String(at + 1)}`, scope: "ancestor", path: `${folderAt(at + 1)}/CLAUDE.md`, real_path: at % 2 === 0 ? `/home/u/originals/${folder}${String(at + 1)}/rules.md` : null })),
    claudeMdFileOf({ id: "local", scope: "workspace", path: `${folderAt(count + 1)}/CLAUDE.local.md` }),
    // 取り込みは 4 階層まで続き、その先は取り込み元の直下に並べる
    ...Array.from({ length: imports }, (_, at) => claudeMdFileOf({ id: `import-${String(at + 1)}`, scope: "workspace", path: `${folderAt(count + 1)}/docs/${folder}${String(at + 1)}.md`, imported_by: at === 0 || at >= 4 ? "local" : `import-${String(at)}` })),
  ];
};

/** 一覧の `id` のファイルの向け先 */
export const claudeMdTargetOf = ({ id, files = CLAUDE_MD_FILES }: { id: string; files?: readonly ClaudeMdFile[] }): string => {
  const file = files.find((one) => one.id === id);
  if (file === undefined) throw new Error(`一覧に無い id: ${id}`);
  return file.target;
};

/** 一覧と本文の応答。`contents` に無いファイルは、パスを題名に持つ短い本文にする */
export const claudeMdHandlers = ({ files = CLAUDE_MD_FILES, contents = {} }: { files?: readonly ClaudeMdFile[]; contents?: Record<string, string> } = {}): HttpHandler[] => [
  http.get("*/api/claude-md", () => HttpResponse.json({ files })),
  http.get("*/api/claude-md/:id", ({ params }) => {
    const id = String(params["id"]);
    const file = files.find((one) => one.id === id);
    if (file === undefined) return HttpResponse.json({ type: "about:blank", title: "Not Found", status: 404, detail: "ファイルが見つかりません" }, { status: 404, headers: { "Content-Type": "application/problem+json" } });
    const content = contents[id] ?? (id === "local" ? LOCAL_CLAUDE_MD : `# ${file.path.split("/").slice(-2).join("/")}\n\n| 区分 | ルール | 備考 |\n| --- | --- | --- |\n| 文章 | 結論から記載する | - |\n| 作業 | 変更の前にバックアップを取る | 設定ファイルに限る |\n`);
    return HttpResponse.json({ file, content: file.status === "ok" ? content : null });
  }),
];
