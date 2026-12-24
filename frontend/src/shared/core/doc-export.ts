// 資料のエクスポート。mdmark の CSS と JavaScript・用語の索引・本文を 1 枚の HTML にまとめる組み立てと、埋め込んだ HTML を除いた Markdown の組み立てと、ブラウザへのダウンロード
import { mdmarkMediaConfig, mdmarkUrls } from "@/shared/adapters/libraries";
import { MDMARK_PARAM_COPY_LABEL, embeddedHtmlRanges } from "@/shared/core/body-links";
import { h } from "@/shared/core/dom-parts";
import type { Item, RecordIndex } from "@/shared/core/records";
import { workspacePath } from "@/shared/core/workspace-path";
import { buildStoredZip } from "@/shared/core/zip-store";

/** 本文の画像の記法がワークスペースの `files/` を指すときの頭 */
export const FILES_REF_PREFIX = "../files/";

/** HTML に `data:` URL で埋める画像の拡張子（小文字）と MIME。ここに無い拡張子は動画・音声として zip に入れる */
export const EMBED_IMAGE_TYPES: Readonly<Record<string, string>> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  svg: "image/svg+xml",
};

/** 資料の書き出しの結果。組み立てたファイルか、取れなかったファイルの本文のパス（本文に出た順） */
export type DocExportResult = { ok: true; name: string; blob: Blob } | { ok: false; missing: string[] };

/** `files/` の中の名前から中身を取る関数（取れなければ `null`） */
type FetchFile = (name: string) => Promise<Blob | null>;

/** エクスポートした 1 枚の HTML の `mdmark.mount` に引き渡す機能のオフ。用語と資料・調査のエイリアスのツールチップ（`glossary`・`backlinks`）は mdmark が描き、ファイルの外を指す機能を止める */
const MDMARK_EXPORT_FEATURES: Record<string, boolean> = {
  comments: false,
  print: false,
  views: false,
};

/** 1 枚の HTML に入れる mdmark の CSS と JavaScript の中身 */
type MdmarkAssets = { css: string; js: string };

/** `mdmarkAssets` の結果。取れたら CSS と JavaScript の中身、取れなければ理由 */
type MdmarkAssetsResult = ({ ok: true } & MdmarkAssets) | { ok: false; reason: string };

/** URL を読み込み、本文を返却する。200 台でないときは投げる */
const fetchText = async (url: string): Promise<string> => {
  const response = await fetch(url, { mode: "cors", credentials: "omit" });
  if (!response.ok) throw new Error(`${url} が ${String(response.status)} を返しました`);
  return response.text();
};

/** 1 枚の HTML に入れる、設定のバージョンの mdmark の CSS と JavaScript の中身を `integrity` なしで取る。取れないときは拒否せず理由を返却する */
export const mdmarkAssets = async (): Promise<MdmarkAssetsResult> => {
  const urls = mdmarkUrls();
  try {
    const [css, js] = await Promise.all([fetchText(urls.css), fetchText(urls.js)]);
    return { ok: true, css, js };
  } catch (error) {
    return { ok: false, reason: `mdmark の CSS と JavaScript を読み込めませんでした（${error instanceof Error ? error.message : String(error)}）` };
  }
};

/** `script` 要素を閉じるタグ。このファイル自身が雛形の `script` 要素の中に入るため、閉じるタグをそのまま書き込まず、つないで作る */
// eslint-disable-next-line @typescript-eslint/no-unnecessary-template-expression -- 閉じるタグをソースにそのまま記載しないため、つないで作る
const SCRIPT_CLOSE = `<${"/"}script>`;

/** HTML の文字として出す文字列にする（`&`・`<`・`>`・`"` を文字参照にする） */
const escapeHtml = (text: string): string => {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
};

/** エクスポートした HTML が起動のときに実行する JavaScript。mdmark の中身から Blob の URL を作って `import()` し、本文を描き */
const DOC_BOOT_SCRIPT = [
  "(async () => {",
  '  const data = JSON.parse(document.getElementById("doc-data").textContent);',
  '  const url = URL.createObjectURL(new Blob([document.getElementById("doc-mdmark").textContent], { type: "text/javascript" }));',
  "  let library;",
  "  try {",
  "    library = await import(url);",
  "  } finally {",
  "    URL.revokeObjectURL(url);",
  "  }",
  '  const root = document.getElementById("doc");',
  "  library.mount({ el: root, markdown: data.source, includes: data.includes, config: { features: data.features, labels: { paramCopy: data.copyLabel }, media: data.media }, index: data.index });",
  // 別のオリジンの http(s) のリンクを新規タブで開く（file: で開くと origin が null になり、http(s) のリンクは全て別のオリジン）
  '  for (const anchor of root.querySelectorAll("a[href]")) {',
  '    const href = anchor.getAttribute("href");',
  '    if (href.startsWith("#")) continue;',
  "    let url;",
  "    try {",
  "      url = new URL(href, location.href);",
  "    } catch {",
  "      continue;",
  "    }",
  '    if ((url.protocol !== "http:" && url.protocol !== "https:") || url.origin === location.origin) continue;',
  '    anchor.setAttribute("target", "_blank");',
  '    anchor.setAttribute("rel", "noopener noreferrer");',
  "  }",
  "})();",
].join("\n");

/** エクスポートした HTML の、本文を配置する枠の幅と余白 */
const DOC_PAGE_STYLE = "body{margin:0}.doc-page{max-width:60rem;margin:0 auto;padding:24px 16px}.doc-title{margin:0 0 16px}";

/** 資料 1 件の本文を、mdmark の CSS と JavaScript を中に持ち、ネットにつながらなくても開ける 1 枚の HTML にする。`item` 自身と取り下げた資料・調査は、ツールチップの索引に入れない。JavaScript が `script` 要素を閉じるタグを含むときは組み立てずに投げる */
export const buildDocHtml = ({
  item,
  source,
  index,
  assets,
  includes = {},
}: {
  item: Item;
  source: string;
  index: RecordIndex;
  assets: MdmarkAssets;
  /** 取り込み先の本文（mdmark の `includes`。キーは本文のフォルダからのパス） */
  includes?: Record<string, string>;
}): string => {
  if (/<\/script/i.test(assets.js)) throw new Error("mdmark の JavaScript が script 要素を閉じるタグを含むため、1 枚の HTML に入れられません");
  if (/<\/style/i.test(assets.css)) throw new Error("mdmark の CSS が </style を含むため、1 枚の HTML に入れられません");
  // mdmark に引き渡す索引。用語集の用語と、item 自身と取り下げたものを除いた資料・調査
  const documents = [...index.data.docs, ...index.data.research]
    .filter((entry) => entry.id !== item.id && entry.withdrawn !== true)
    .map((entry) => ({
      id: entry.id,
      path: `${entry.id}.mark.md`,
      title: entry.title,
      ...(entry.aliases === undefined ? {} : { aliases: entry.aliases }),
      ...(entry.description === undefined ? {} : { description: entry.description }),
    }));
  const terms = index.data.terms.map((term) => ({
    id: term.id,
    term: term.title,
    meaning: term.meaning ?? "",
    ...(term.aliases === undefined ? {} : { aliases: term.aliases }),
  }));
  // 本文・索引・文言を 1 つの JSON にする。`<` は HTML を壊さないよう、エスケープした構造で入れる
  const data = JSON.stringify({
    source,
    includes,
    index: { docs: documents, terms },
    features: MDMARK_EXPORT_FEATURES,
    copyLabel: MDMARK_PARAM_COPY_LABEL,
    media: mdmarkMediaConfig(),
  }).replace(/</g, "\\u003c");
  const title = escapeHtml(item.title);
  return [
    "<!doctype html>",
    '<html lang="ja">',
    "<head>",
    '<meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    `<title>${title}</title>`,
    `<style>${assets.css}</style>`,
    `<style>${DOC_PAGE_STYLE}</style>`,
    "</head>",
    "<body>",
    '<main class="doc-page">',
    `<h1 class="doc-title">${title}</h1>`,
    '<div id="doc"></div>',
    "</main>",
    `<script type="application/json" id="doc-data">${data}${SCRIPT_CLOSE}`,
    `<script type="text/plain" id="doc-mdmark">${assets.js}${SCRIPT_CLOSE}`,
    `<script>${DOC_BOOT_SCRIPT}${SCRIPT_CLOSE}`,
    "</body>",
    "</html>",
    "",
  ].join("\n");
};

/** 本文から `<!-- html -->` 〜 `<!-- /html -->` の範囲をマーカーの行ごと除き、空行が 3 つ以上続くところを 2 つにまとめた Markdown を返却する */
export const stripEmbeddedHtml = (source: string): string => {
  const removed = new Set<number>();
  for (const { open, close } of embeddedHtmlRanges(source)) {
    for (let line = open; line <= close; line += 1) removed.add(line);
  }
  return source
    .split("\n")
    .filter((_line, position) => !removed.has(position + 1))
    .join("\n")
    .replace(/\n{4,}/g, "\n\n\n");
};

/** `Blob` をファイルとして端末に保存させる。`Blob` の URL を `download` を持つ `a` で開き、URL を解放する */
export const downloadBlob = ({ name, blob }: { name: string; blob: Blob }): void => {
  const url = URL.createObjectURL(blob);
  const anchor = h({ tag: "a", attrs: { href: url, download: name } });
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
};

/** 文字をファイルとして端末に保存させる */
export const downloadText = ({ name, text, type }: { name: string; text: string; type: "text/html" | "text/markdown" }): void => {
  downloadBlob({ name, blob: new Blob([text], { type: `${type};charset=utf-8` }) });
};

/** 行の頭の引用・リストの記号 */
const LINE_PREFIX = /^(?:[ \t]*(?:>|[-*+]|\d+[.)])[ \t]?)*[ \t]*/;
/** 行内のコード */
const INLINE_CODE = /(`+)[\s\S]*?\1/g;
/** 画像の記法のパス */
const IMAGE_PATH = /!\[[^\]]*\]\(\s*(<[^>]*>|[^\s)]+)(?:\s+"[^"]*")?\s*\)/g;

/** コードブロック・行内のコード・埋め込んだ HTML の範囲の外の画像の記法のうち、`FILES_REF_PREFIX` で始まるパスを本文に出た順に重なりなく返却する */
export const embeddedFileRefs = (source: string): string[] => {
  const htmlLines = new Set<number>();
  for (const { open, close } of embeddedHtmlRanges(source)) {
    for (let line = open; line <= close; line += 1) htmlLines.add(line);
  }
  const refs: string[] = [];
  // 開いているフェンスの記号と、閉じるのに要る数
  let fence: { symbol: string; count: number } | null = null;
  // 直前の行が空行か字下げのコードの行（字下げのコードを始められる）
  let codeMayStart = true;
  source.split("\n").forEach((line, index) => {
    const stripped = line.replace(LINE_PREFIX, "");
    // フェンスの中と、フェンスを閉じる行は飛ばす
    if (fence !== null) {
      if (new RegExp(`^${fence.symbol}{${String(fence.count)},}[ \\t]*$`).test(stripped)) fence = null;
      return;
    }
    const opened = /^(`{3,}|~{3,})/.exec(stripped);
    if (opened !== null) {
      const [, run = ""] = opened;
      fence = { symbol: run.charAt(0), count: run.length };
      return;
    }
    const indented = codeMayStart && /^( {4}|\t)/.test(line);
    codeMayStart = line.trim() === "" || indented;
    // 字下げのコード・空行・埋め込んだ HTML の範囲は飛ばす
    if (indented || line.trim() === "" || htmlLines.has(index + 1)) return;
    for (const matched of line.replace(INLINE_CODE, "").matchAll(IMAGE_PATH)) {
      const [, raw = ""] = matched;
      const written = raw.startsWith("<") && raw.endsWith(">") ? raw.slice(1, -1) : raw;
      if (written.startsWith(FILES_REF_PREFIX) && !refs.includes(written)) refs.push(written);
    }
  });
  return refs;
};

/** `#`・`?` より前と、それ以降（再生位置など）に分ける */
const splitSuffix = (path: string): { head: string; suffix: string } => {
  const at = path.search(/[#?]/);
  return at < 0 ? { head: path, suffix: "" } : { head: path.slice(0, at), suffix: path.slice(at) };
};

/** 本文のパスをデコードした `files/` の中の名前にする。デコードできなければ `null` */
const fileName = (written: string): string | null => {
  try {
    return decodeURIComponent(splitSuffix(written.slice(FILES_REF_PREFIX.length)).head);
  } catch (error) {
    if (error instanceof URIError) return null;
    throw error;
  }
};

/** 拡張子（小文字）が埋める画像なら MIME を返却する */
const imageType = (name: string): string | undefined => {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? undefined : EMBED_IMAGE_TYPES[name.slice(dot + 1).toLowerCase()];
};

/** `Blob` を `data:` URL にする */
const dataUrl = async ({ blob, type }: { blob: Blob; type: string }): Promise<string> => {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return `data:${type};base64,${btoa(binary)}`;
};

/** 本文の画像の記法のパスの部分だけを置き換える（`<…>` の囲みとタイトルは残す） */
const replaceRefs = ({ source, replacements }: { source: string; replacements: ReadonlyMap<string, string> }): string =>
  source.replace(IMAGE_PATH, (whole: string, path: string) => {
    const wrapped = path.startsWith("<") && path.endsWith(">");
    const value = replacements.get(wrapped ? path.slice(1, -1) : path);
    // 置き換えの対象でないパス: そのまま残す
    if (value === undefined) return whole;
    const start = whole.indexOf(path, whole.indexOf("]("));
    return whole.slice(0, start) + (wrapped ? `<${value}>` : value) + whole.slice(start + path.length);
  });

/** 本文が指すファイルを取り、画像は `data:` URL で HTML に埋め、動画・音声があれば HTML と一緒に zip にして返却する */
export const buildDocExport = async ({
  item,
  source,
  index,
  assets,
  includes = {},
  fetchFile,
  now,
}: {
  item: Item;
  source: string;
  index: RecordIndex;
  assets: MdmarkAssets;
  includes?: Record<string, string>;
  fetchFile: FetchFile | null;
  now: Date;
}): Promise<DocExportResult> => {
  const htmlName = `${item.id}.html`;
  const htmlBlob = (text: string): Blob => new Blob([text], { type: "text/html;charset=utf-8" });
  // 配る書き出し: 本文の参照をそのまま入れる
  if (fetchFile === null) return { ok: true, name: htmlName, blob: htmlBlob(buildDocHtml({ item, source, index, assets, includes })) };
  const refs = embeddedFileRefs(source).map((written) => ({ written, name: fileName(written) }));
  // 名前ごとに 1 回だけ取る
  const fetched = new Map<string, Blob | null>();
  for (const { name } of refs) {
    if (name !== null && !fetched.has(name)) fetched.set(name, await fetchFile(name));
  }
  const missing = refs.filter(({ name }) => name === null || fetched.get(name) === null).map(({ written }) => written);
  if (missing.length > 0) return { ok: false, missing };
  const replacements = new Map<string, string>();
  const media: { name: string; data: Blob }[] = [];
  for (const { written, name } of refs) {
    const blob = fetched.get(name as string) as Blob;
    const type = imageType(name as string);
    if (type !== undefined) {
      replacements.set(written, await dataUrl({ blob, type }));
      continue;
    }
    const { head, suffix } = splitSuffix(written.slice(FILES_REF_PREFIX.length));
    replacements.set(written, `./${item.id}_files/${head}${suffix}`);
    const entryName = `${item.id}_files/${name as string}`;
    if (!media.some((entry) => entry.name === entryName)) media.push({ name: entryName, data: blob });
  }
  const html = buildDocHtml({ item, source: replaceRefs({ source, replacements }), index, assets, includes });
  // 動画・音声が無い: 1 枚の HTML
  if (media.length === 0) return { ok: true, name: htmlName, blob: htmlBlob(html) };
  const zip = await buildStoredZip({ entries: [{ name: htmlName, data: htmlBlob(html) }, ...media], modified: now });
  return { ok: true, name: `${item.id}.zip`, blob: zip };
};

/** ワークスペースのファイルの配信から中身を取る。200 でないときと通信に失敗したときは `null` */
export const fetchWorkspaceFile = async (name: string): Promise<Blob | null> => {
  const encoded = name.split("/").map(encodeURIComponent).join("/");
  try {
    const response = await fetch(`${workspacePath()}/files/${encoded}`);
    return response.ok ? await response.blob() : null;
  } catch (error) {
    if (error instanceof TypeError) return null;
    throw error;
  }
};
