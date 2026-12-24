// 資料の本文の取り込みのマーカーのパスを集め、ワークスペースの直下からのパスに解決して、入れ子まで取り込み先の本文を取得する
import { embeddedIncludeText, isEmbedded } from "@/shared/core/embedded";
import { workspacePath } from "@/shared/core/workspace-path";

/** ワークスペースの配信のパスに続ける、テキストの取得のパスの頭 */
export const TEXT_BASE_PATH = "/text/";

/** 項目の `body`（`.mindstella/` からのパス）をワークスペースの直下からのパスにするときの基準のフォルダ */
const RECORDS_DIR = ".mindstella";

/** 取り込みのマーカー `<!-- include: {JSON} -->` */
const INCLUDE_MARKER = /<!--\s*include:\s*(\{.*?\})\s*-->/g;

/** フェンスのコードブロックの開始・終了の行（``` か ~~~ が 3 つ以上） */
const FENCE_LINE = /^\s{0,3}(`{3,}|~{3,})/;

/** 行内のコード（バッククォートで囲んだ範囲） */
const INLINE_CODE = /(`+)[^`]*?\1/g;

/** Markdown とみなす取り込み先の拡張子（中の取り込みのマーカーもたどる） */
const MARKDOWN_SUFFIX = /\.(md|markdown)$/i;

/** `/` で区切ったパスの `.`・`..` を解く。先頭から上へ出る `..` は残す */
const normalizePath = (path: string): string => {
  const out: string[] = [];
  for (const segment of path.split("/")) {
    if (segment === "" || segment === ".") continue;
    // 上へ出る: 直前が通常のフォルダなら 1 つ戻り、無いか `..` なら `..` を残す
    if (segment === "..") {
      if (out.length > 0 && out.at(-1) !== "..") out.pop();
      else out.push("..");
      continue;
    }
    out.push(segment);
  }
  return out.join("/");
};

/** パスのフォルダの部分（末尾の `/` を含む。フォルダが無ければ空） */
const folderOf = (path: string): string => {
  const index = path.lastIndexOf("/");
  return index < 0 ? "" : path.slice(0, index + 1);
};

/** 正規化したパスがワークスペースの外部（先頭が `..`）か空なら null、それ以外はそのまま返却する */
const insideWorkspace = (path: string): string | null => {
  return path === "" || path === ".." || path.startsWith("../") ? null : path;
};

/** 項目の `body`（`.mindstella/` からのパス）を `.mindstella/` を基準に解決したワークスペースの直下からのパスにする。外部なら null */
export const bodyDocPath = (body: string): string | null => {
  return insideWorkspace(normalizePath(`${RECORDS_DIR}/${body}`));
};

/** マーカーの JSON の `path`（文字列のときだけ。`#` 以降を除く） */
const markerPath = (json: string): string | null => {
  let parsed: unknown;
  try {
    parsed = JSON.parse(json);
  } catch {
    // 読めないマーカーは mdmark が記載の警告を出す
    return null;
  }
  if (typeof parsed !== "object" || parsed === null) return null;
  const path = (parsed as { path?: unknown }).path;
  if (typeof path !== "string") return null;
  const bare = path.split("#")[0] ?? "";
  return bare === "" ? null : bare;
};

/** フェンスのコードブロックの外部の行（行内のコードを除いた文字） */
const linesOutsideCode = (markdown: string): string[] => {
  const lines: string[] = [];
  let fence: string | null = null;
  for (const line of markdown.split("\n")) {
    const opener = FENCE_LINE.exec(line)?.[1];
    // フェンスの中: 同じ記号で同じ長さ以上の行で閉じるまで飛ばす
    if (fence !== null) {
      if (opener !== undefined && opener[0] === fence[0] && opener.length >= fence.length) fence = null;
      continue;
    }
    // フェンスの開始
    if (opener !== undefined) {
      fence = opener;
      continue;
    }
    lines.push(line.replace(INLINE_CODE, ""));
  }
  return lines;
};

/** Markdown の取り込みのマーカーのパスを、描く文書のフォルダからのパス（mdmark の `includes` のキー）にして集める */
export const collectIncludeKeys = ({ markdown, fromKey }: { markdown: string; fromKey: string }): string[] => {
  const keys: string[] = [];
  const base = folderOf(fromKey);
  for (const line of linesOutsideCode(markdown)) {
    for (const match of line.matchAll(INCLUDE_MARKER)) {
      const path = markerPath(match[1] ?? "");
      if (path === null) continue;
      const key = normalizePath(`${base}${path}`);
      if (!keys.includes(key)) keys.push(key);
    }
  }
  return keys;
};

/** 取り込み先のキーを、本文のファイルのパスを基準にワークスペースの直下からのパスにする。外部・空なら null */
export const toWorkspacePath = ({ docPath, key }: { docPath: string; key: string }): string | null => {
  return insideWorkspace(normalizePath(`${folderOf(docPath)}${key}`));
};

/** 本文と取得した本文の取り込み先をたどり、取得できたものだけをキー → 本文にする */
export const loadIncludes = async ({
  markdown,
  docPath,
  load,
}: {
  markdown: string;
  docPath: string;
  load: (path: string) => Promise<string | null>;
}): Promise<Record<string, string>> => {
  const result: Record<string, string> = {};
  const visited = new Set<string>();
  let pending = collectIncludeKeys({ markdown, fromKey: "" });
  while (pending.length > 0) {
    // 同じ段のキーは並行で取得する（たどったキー・外部のパスは飛ばす）
    const targets = pending.filter((key) => !visited.has(key));
    for (const key of targets) visited.add(key);
    const fetched = await Promise.all(
      targets.map(async (key) => {
        const path = toWorkspacePath({ docPath, key });
        return { key, text: path === null ? null : await load(path) };
      }),
    );
    pending = [];
    for (const { key, text } of fetched) {
      // 取得できない: 結果に入れない（mdmark が記載の警告を出す）
      if (text === null) continue;
      result[key] = text;
      // Markdown の取り込み先は、中の取り込みのマーカーもたどる
      if (MARKDOWN_SUFFIX.test(key)) pending.push(...collectIncludeKeys({ markdown: text, fromKey: key }));
    }
  }
  return result;
};

/** ワークスペースのテキストを取得し、200 なら本文、それ以外とネットワークの失敗は null を返却する（配る書き出しは埋め込みの記録から返却する） */
export const fetchWorkspaceText = async (path: string): Promise<string | null> => {
  // 配る書き出し: 書き出した時点の取り込み先を埋め込みの記録から返却する
  if (isEmbedded()) return embeddedIncludeText(path);
  const encoded = path.split("/").map(encodeURIComponent).join("/");
  try {
    const response = await fetch(`${workspacePath()}${TEXT_BASE_PATH}${encoded}`);
    return response.ok && response.status === 200 ? await response.text() : null;
  } catch {
    // ネットワークの失敗: 取り込み先を取得できないものとして扱う
    return null;
  }
};
