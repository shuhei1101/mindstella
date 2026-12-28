/* eslint-disable @typescript-eslint/no-non-null-assertion -- 正規表現の捕捉と描いた直後の要素を指す */
// 描いた本文の加工（行のマーカー・図と HTML の入れ物・見出しと本文のマーカー・選んだ範囲の箇所・図の描画）
import { getLibrary, libraryState, loadLibrary, mdmarkMapConfig, mdmarkMediaConfig, syntaxUrl } from "@/shared/adapters/libraries";
import { COMMENT_MATCH_IGNORE } from "@/shared/adapters/mdmark-elements";
import { h, markupIcon } from "@/shared/core/dom-parts";
import { SECTION_OPEN_ATTR } from "@/shared/core/markdown-decorate";
import { KIND_KEYS, KIND_SPECS, type Kind, type KindMark } from "@/shared/core/kinds";
import { RECORD_ID_PATTERN } from "@/shared/core/record-ids";
import type { Location, RecordIndex } from "@/shared/core/records";
import { type LookupThread, type OpenThread, resolveThreadId } from "@/shared/core/thread-ids";
import { TOOLTIP_ATTR } from "@/shared/core/tooltips";
import { formatElapsed } from "@/shared/core/voice";
import { workspacePath } from "@/shared/core/workspace-path";
import { describeWaitLimit, waitLimitMs } from "@/shared/core/wait-limits";

/** 差分の取り出し元が返却するリビジョン */
type Revision = { id: string; at: string; label: string };

/** 差分の取り出し元（リビジョンの一覧と、リビジョンごとの本文） */
type DiffSource = {
  revisions: (docId: string) => Promise<Revision[]>;
  content: (input: { docId: string; revisionId: string }) => Promise<string>;
};

/** mdmark の `mount` に指定する値 */
type MountOptions = {
  /** 描く先の要素 */
  el: HTMLElement;
  markdown: string;
  config: { features: Record<string, boolean>; labels?: { paramCopy?: string }; map?: Record<string, unknown>; media?: { "max-height": string }; syntax?: { url: string } };
  baseMarkdown?: string;
  docId?: string;
  diffMode?: "open";
  diffSource?: DiffSource;
  mediaAutoplay?: () => boolean;
  /** 取り込みのマーカーが指す取り込み先の本文（キーは描く文書のフォルダからのパス） */
  includes?: Record<string, string>;
  /** 本文の状態を保存・復元するときに、描く文書を見分けるキー */
  documentKey?: string;
};

/** 原文の差分で比べる項目の ID と、選んだ時点と今の本文 */
type BodyDiffSource = { docId: string; before: string; after: string };

/** 原文の差分の取り出し元が返却する、選んだ時点のリビジョンの ID */
const BEFORE_REVISION_ID = "selected";
/** 原文の差分の取り出し元が返却する、今のリビジョンの ID */
const AFTER_REVISION_ID = "current";

/** 選んだ時点と今の 2 つのリビジョンだけを新しい順に返却する取り出し元 */
const diffSourceOf = ({ before, after }: BodyDiffSource): DiffSource => {
  const now = new Date().toISOString();
  return {
    revisions: () =>
      Promise.resolve([
        { id: AFTER_REVISION_ID, at: now, label: "今" },
        { id: BEFORE_REVISION_ID, at: now, label: "選んだ時点" },
      ]),
    content: ({ revisionId }) => Promise.resolve(revisionId === BEFORE_REVISION_ID ? before : after),
  };
};

/** 読み込んだ mdmark の、ここで使用するインターフェース */
type Mdmark = {
  mount: (options: MountOptions) => { update?: unknown; destroy?: () => void } | undefined;
  render: (input: { markdown: string; config: { features: Record<string, boolean> }; includes?: Record<string, string> }) => string;
  collectMatches: (input: { index: { docs: { id: string; path: string; title: string }[]; terms: { id: string; term: string; meaning: string }[] }; documents: Record<string, string> }) => { byDocument: Record<string, { id: string; line: number; start: number; end: number }[] | undefined> };
};

/** 読み込んだ mermaid の、ここで使用するインターフェース */
type Mermaid = {
  initialize: (config: Record<string, unknown>) => void;
  // eslint-disable-next-line local/object-params -- mermaid の API が位置引数で受ける
  render: (id: string, source: string) => Promise<{ svg: string }>;
};

/** 読み込めなかったライブラリの名前を出す通知の要素を返却する */
export const libraryNotice = ({ names, what }: { names: string[]; what: string }): HTMLElement =>
  h({
    tag: "div",
    attrs: { class: "lib-error", role: "alert" },
    children: [
      h({ tag: "div", children: [`${what}を表示できません。読み込めなかったライブラリ: ${names.join("・")}`] }),
      h({ tag: "div", attrs: { class: "muted" }, children: ["通信を確認して、ページを再読み込みしてください。"] }),
    ],
  });

const mdmarkOf = (): Mdmark => getLibrary("mdmark") as Mdmark;
const mermaidOf = (): Mermaid => getLibrary("mermaid") as Mermaid;

/** 引き渡したライブラリのうち、読み込めていないものの名前を返却する */
const missingLibraries = (names: ("mdmark" | "mermaid")[]): ("mdmark" | "mermaid")[] => names.filter((name) => libraryState(name) !== "ready");


/** 図の入れ物が原文を持つ属性の名前 */
export const DIAGRAM_SOURCE_ATTR = "data-source";

/** `mdmark.mount` の `config.features` に引き渡す、プレビューの画面と重なる機能のオフ（機能ごとの重なる画面の機能は外部ライブラリ『mdmark』）。ほかの機能（コードの色付け・コードブロックのバーと行の部品・印刷など）は既定のオンのまま。表の機能（`table`）はここではオフで持ち、`renderMarkdown` が `table` を偽で受けないときだけオンで指定する */
const MDMARK_FEATURES: Record<string, boolean> = {
  glossary: false,
  backlinks: false,
  comments: false,
  print: true,
  anchors: false,
  sections: false,
  table: false,
  toc: false,
  views: false,
  mermaid: false,
  "side-toc": false,
  "back-to-top": false,
  "diagram-resize": false,
  lightbox: false,
};

/** mdmark の操作できる部品の今の値をコピーするボタン（`.mdmark-param-copy`）に出す文言 */
export const MDMARK_PARAM_COPY_LABEL = "今の値をコピー";

// ─── 本文の行のマーカー ───

/** 本文のブロックの要素が持つ、元の Markdown の先頭の行（1 始まり）の属性 */
export const LINE_ATTR = "data-line-start";

/** Markdown の中の `html` のコードブロックを置き換えた、HTML の本文の枠の入れ物の class */
export const HTML_BLOCK_CLASS = "html-block";

/** mdmark が属性を付けないコードブロックの `pre` を、キーボードのフォーカスで止まり横にスクロールできる要素にする属性（mdmark がフェンスのコードブロックに付ける値と同じ） */
export const CODE_BLOCK_ATTRS: Readonly<Record<string, string>> = { tabindex: "0", "aria-label": "コード" };

/** HTML の本文の開きタグが持つ、中身が始まる元の HTML の行（1 始まり）の属性。サーバーが追加する */
export const HTML_LINE_ATTR = "data-line";

/** 項目の値を描いた要素が持つ、項目のキーのパスの属性 */
export const VALUE_KEY_ATTR = "data-key";

/** mdmark が描いたブロックが持つ、元の Markdown のブロックの開始の行（0 始まり）の属性 */
const SOURCE_LINE_ATTR = "data-source-line";

/** mdmark が描いた、埋め込んだ HTML の範囲の要素の class */
export const EMBEDDED_HTML_CLASS = "mdmark-html";

/** 埋め込んだ HTML の範囲の差分の要素の class */
export const RANGE_DIFF_CLASS = "html-diff-range";

/** 埋め込んだ HTML の範囲の差分で、「描いた結果（変更前）」（`before`）と「描いた結果（変更後）」（`after`）の入れ物が持つ属性 */
export const RANGE_VIEW_ATTR = "data-range-view";

/** 全ての段階の見出しのセレクター */
export const HEADING_SELECTOR = "h1, h2, h3, h4, h5, h6";

/** 本文のファイルのパスを解決する基準（資料のフォルダを表す配信のパスのうち、ワークスペースのパスの頭より後ろ。`../files/{名前}` は `/w/{workspace}/files/{名前}` になる） */
const FILE_BASE_PATH = "/docs/";

/** 本文の中でファイルを指す要素と属性 */
const FILE_SOURCE_SELECTORS: readonly { selector: string; attr: string }[] = [
  { selector: "img[src]", attr: "src" },
  { selector: "video[src]", attr: "src" },
  { selector: "video[poster]", attr: "poster" },
  { selector: "audio[src]", attr: "src" },
  { selector: "source[src]", attr: "src" },
  // mdmark の表のセルの中の動画・音声の再生のボタン（押すと `data-media-src` を `src` にした再生のダイアログを開く）
  { selector: "[data-media-src]", attr: "data-media-src" },
  { selector: "[data-media-poster]", attr: "data-media-poster" },
];

/** mdmark の再生のボタン（表のセルの中の動画・音声） */
const MEDIA_OPENER_SELECTOR = "button.mdmark-media-open[data-media-src]";

/** mdmark の再生のダイアログ（描いた本文の要素の中へ追加される） */
const MEDIA_MODAL_SELECTOR = "dialog.mdmark-media-modal";

/** 録音中の印の読み上げの名前 */
const BLOCKED_LABEL = "録音中のため再生できません";

/** 再生位置のスライダーの読み上げの名前 */
const SEEK_LABEL = "再生位置";

/** 要素へ届かせない再生のキー */
const PLAY_KEYS: ReadonlySet<string> = new Set([" ", "k"]);

/** 1 つの動画の再生バーを削除するか音声の再生バーを見えなくし、録音中のマーカーと再生位置のスライダーのバーを配置する。戻す関数を返却する */
const blockOneMedia = ({ media, onBlockedPlay }: { media: HTMLMediaElement; onBlockedPlay: () => void }): (() => void) => {
  const audio = media instanceof HTMLAudioElement;
  // 音声はバーの位置に重ねて幅を失うため、重ねる前の幅をバーに持たせる
  const width = media.getBoundingClientRect().width;
  const hadControls = media.hasAttribute("controls");
  // 音声: 再生バーを削除するとブラウザが要素を表示しなくなり、画面に入ったことを mdmark が判定できないため、残して CSS で見えなくする
  if (!audio) media.removeAttribute("controls");
  const wrap = document.createElement("span");
  wrap.className = audio ? "media-blocked media-blocked-audio" : "media-blocked";
  const bar = document.createElement("span");
  bar.className = "media-blocked-bar";
  if (audio) bar.style.width = `${String(width)}px`;
  const mark = document.createElement("button");
  mark.type = "button";
  mark.setAttribute("aria-label", BLOCKED_LABEL);
  mark.setAttribute(TOOLTIP_ATTR, BLOCKED_LABEL);
  mark.className = "media-blocked-play";
  mark.append(markupIcon("mic"));
  mark.addEventListener("click", onBlockedPlay);
  const seek = document.createElement("input");
  seek.type = "range";
  seek.min = "0";
  seek.step = "any";
  seek.setAttribute("aria-label", SEEK_LABEL);
  seek.className = "media-blocked-seek";
  // スライダーの値と読み上げを要素の今の位置と長さに合わせる
  const sync = (): void => {
    seek.max = String(Number.isFinite(media.duration) ? media.duration : 0);
    seek.value = String(media.currentTime);
    seek.setAttribute("aria-valuetext", `${formatElapsed(media.currentTime)} / ${formatElapsed(media.duration)}`);
  };
  // `play()` を呼ばずに再生位置だけを書き換える
  const onSeek = (): void => {
    media.currentTime = Number(seek.value);
    sync();
  };
  seek.addEventListener("input", onSeek);
  const mediaEvents = ["loadedmetadata", "durationchange", "timeupdate", "seeked"] as const;
  for (const name of mediaEvents) media.addEventListener(name, sync);
  sync();
  bar.append(mark, seek);
  media.replaceWith(wrap);
  wrap.append(media, bar);
  return () => {
    for (const name of mediaEvents) media.removeEventListener(name, sync);
    if (hadControls) media.setAttribute("controls", "");
    if (wrap.isConnected) wrap.replaceWith(media);
  };
};

/** `blockMedia` で再生させない間の要素 */
const blockedRoots = new Set<HTMLElement>();

/** 描いた本文の要素が `blockMedia` で再生させない要素の中にあるか */
const isMediaBlocked = (el: HTMLElement): boolean => [...blockedRoots].some((root) => root.contains(el));

/** 録音中は、描いた本文（中に追加された再生のダイアログを含む）の動画の再生バーを削除し、音声の再生バーを見えなくして、録音中のマーカーと、`play()` を呼ばずに再生位置だけを動かすスライダーを配置する。再生のダイアログは再生を始めずに開かせる。要素へのクリックと再生のキーは要素へ届かせず `onBlockedPlay` を呼ぶ。戻す関数を返却する */
export const blockMedia = ({ root, onBlockedPlay }: { root: HTMLElement; onBlockedPlay: () => void }): (() => void) => {
  blockedRoots.add(root);
  const restores = new Map<HTMLMediaElement, () => void>();
  const block = (media: HTMLMediaElement): void => {
    if (restores.has(media)) return;
    restores.set(media, blockOneMedia({ media, onBlockedPlay }));
  };
  for (const media of root.querySelectorAll<HTMLMediaElement>("video, audio")) block(media);
  // 後から追加された再生のダイアログの動画・音声も同じく扱う
  const observer = new MutationObserver((records) => {
    for (const record of records) {
      for (const node of record.addedNodes) {
        if (node instanceof HTMLMediaElement) block(node);
        else if (node instanceof Element) for (const media of node.querySelectorAll<HTMLMediaElement>("video, audio")) block(media);
      }
    }
  });
  observer.observe(root, { childList: true, subtree: true });
  // 要素へのクリックと再生のキーは捕捉の段階で止める
  const onClick = (event: MouseEvent): void => {
    if (!(event.target instanceof HTMLMediaElement)) return;
    event.preventDefault();
    event.stopPropagation();
    onBlockedPlay();
  };
  const onKeyDown = (event: KeyboardEvent): void => {
    if (!(event.target instanceof HTMLMediaElement) || !PLAY_KEYS.has(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    onBlockedPlay();
  };
  root.addEventListener("click", onClick, true);
  root.addEventListener("keydown", onKeyDown, true);
  return () => {
    blockedRoots.delete(root);
    observer.disconnect();
    root.removeEventListener("click", onClick, true);
    root.removeEventListener("keydown", onKeyDown, true);
    for (const restore of restores.values()) restore();
  };
};

/** スキームを持つ値（`https:`・`data:`・`blob:` など） */
const URL_SCHEME = /^[A-Za-z][A-Za-z0-9+.-]*:/;

/** mdmark の map の範囲の入れ物の class（中の mermaid の原文を mdmark の map の部品が読み込んで描く） */
const MAP_CLASS = "mdmark-map";

/** 埋め込んだ HTML の範囲の要素が持つ、範囲の始まりのマーカー `<!-- html -->` の行（1 始まり）の属性 */
const HTML_OPEN_ATTR = "data-html-open";

/** 埋め込んだ HTML の範囲の要素が持つ、範囲の終了のマーカー `<!-- /html -->` の行（1 始まり）の属性 */
const HTML_CLOSE_ATTR = "data-html-close";

/** 行全体が `<!-- html -->` の範囲の始まりのマーカー（間の空白を許可する） */
const EMBEDDED_HTML_OPEN_LINE = /^\s*<!--\s*html\s*-->\s*$/;

/** 行全体が `<!-- /html -->` の範囲の終了のマーカー（間の空白を許可する） */
const EMBEDDED_HTML_CLOSE_LINE = /^\s*<!--\s*\/html\s*-->\s*$/;

/** 元の行のマーカー（`data-line-start`）を付けるブロックの要素 */
const LINE_MARK_TAGS: ReadonlySet<string> = new Set(["H1", "H2", "H3", "H4", "H5", "H6", "P", "LI", "TR", "PRE"]);

/** 開始の行の行頭の空白・引用の `>`・リストのマーカーを除いた先が、フェンス（```` ``` ```` か `~~~`）で始まる行 */
const FENCE_LINE = /^(?:[ \t]*(?:>|[-*+]|\d+[.)])[ \t]?)*[ \t]*(```|~~~)/;

/** mdmark が付けた `data-source-line`（0 始まり）を元の行の印 `data-line-start`（1 始まり。フェンスのコードは中身の最初の行）に読み替え、全ての `data-source-line` を外す。段落を持つリストの項目は中の段落が印を持つので付けない */
const convertSourceLines = ({ root, source }: { root: HTMLElement; source: string }): void => {
  const lines = source.split("\n");
  for (const element of root.querySelectorAll<HTMLElement>(`[${SOURCE_LINE_ATTR}]`)) {
    const start = Number(element.getAttribute(SOURCE_LINE_ATTR));
    element.removeAttribute(SOURCE_LINE_ATTR);
    if (!LINE_MARK_TAGS.has(element.tagName)) continue;
    if (element.tagName === "LI" && element.querySelector(":scope > p") !== null) continue;
    const fence = element.tagName === "PRE" && FENCE_LINE.test(lines[start] ?? "") ? 1 : 0;
    element.setAttribute(LINE_ATTR, String(start + 1 + fence));
  }
};

/** 解決した配信のパスを控える属性（`src` は `data-file-src`、`data-media-src` は `data-file-media-src`） */
const fileAttrOf = (attr: string): string => `data-file-${attr.replace(/^data-/, "")}`;

/** mdmark が描いた本文の `img`・`video`・`audio`・`source` と再生のボタンの相対パスを、ワークスペースのパスの頭を付けた `FILE_BASE_PATH` を基準に解決し、属性から外して `data-file-{属性}` に控える（埋め込んだ HTML の範囲の中は除く。バージョンを付ける前にバージョンの無い URL を要求させない） */
export const resolveFileSources = (root: HTMLElement): void => {
  const base = `${location.origin}${workspacePath()}${FILE_BASE_PATH}`;
  for (const { selector, attr } of FILE_SOURCE_SELECTORS) {
    for (const element of root.querySelectorAll(selector)) {
      if (element.closest(`.${EMBEDDED_HTML_CLASS}`) !== null) continue;
      const value = element.getAttribute(attr) ?? "";
      // 絶対 URL・`/` で始まる値・`#` だけの値は、ワークスペースのファイルを指さない
      if (URL_SCHEME.test(value) || value.startsWith("/") || value.startsWith("#")) continue;
      const resolved = new URL(value, base);
      element.removeAttribute(attr);
      element.setAttribute(fileAttrOf(attr), `${resolved.pathname}${resolved.search}${resolved.hash}`);
    }
  }
};

/** 配信のパスの後ろの `#` の部分（動画の再生位置など）を分ける */
const splitHash = (path: string): { file: string; hash: string } => {
  const at = path.indexOf("#");
  return at < 0 ? { file: path, hash: "" } : { file: path.slice(0, at), hash: path.slice(at) };
};

/** ファイルの今の `ETag` を `HEAD` で取得する。取得できなければ（中止を含む）null */
const fetchFileVersion = async ({ file, signal }: { file: string; signal: AbortSignal }): Promise<string | null> => {
  try {
    const response = await fetch(file, { method: "HEAD", cache: "no-store", signal });
    return response.ok ? response.headers.get("ETag") : null;
  } catch {
    // 問い合わせの失敗: 使用する側が、バージョンを付けないか、今の URL を保つ
    return null;
  }
};

/** 本文の中でファイルを指す属性 */
const FILE_ATTRS: readonly string[] = [...new Set(FILE_SOURCE_SELECTORS.map(({ attr }) => attr))];

/** 読み込みの失敗の警告の対象になる属性（`poster` の失敗は警告しない） */
const MEDIA_SOURCE_ATTRS: ReadonlySet<string> = new Set(["src", "data-media-src"]);

/** 埋め込みの要素の後ろの警告。無ければ null */
const embedWarningOf = (media: Element): Element | null => (media.nextElementSibling?.classList.contains("embed-warning") === true ? media.nextElementSibling : null);

/** 読み込むファイルを替えた要素の警告を削除する。`source` は `src` を替えても読み込み直さないため、親の動画・音声を読み込み直す */
const reloadEmbed = (element: Element): void => {
  const media = element.tagName === "SOURCE" ? element.parentElement : element;
  if (media === null) return;
  embedWarningOf(media)?.remove();
  if (media !== element && media instanceof HTMLMediaElement) media.load();
};

/** `resolveFileSources` が控えた `data-file-{属性}` のパスごとに `HEAD` で `ETag` を取得し、`{パス}?v={ETag}` を元の属性に設定する（開き直すたびに問い合わせ、上書きしたファイルを新規バージョンの URL で要求させる）。`recheck`（描いた後の再確認）では、値が変わる要素だけを替えて警告を削除し、取得できなければ変えない。`isCurrent` が偽なら応答を適用しない */
export const versionFileSources = async ({ root, signal, isCurrent, recheck }: { root: HTMLElement; signal: AbortSignal; isCurrent: () => boolean; recheck: boolean }): Promise<void> => {
  const targets = FILE_ATTRS.flatMap((attr) => [...root.querySelectorAll(`[${fileAttrOf(attr)}]`)].map((element) => ({ element, attr, path: element.getAttribute(fileAttrOf(attr)) ?? "" })));
  // 同じ本文の同じファイルは 1 回のみ問い合わせる
  const files = [...new Set(targets.map(({ path }) => splitHash(path).file))];
  const versions = new Map(await Promise.all(files.map(async (file) => [file, await fetchFileVersion({ file, signal })] as const)));
  if (!isCurrent()) return;
  for (const { element, attr, path } of targets) {
    const { file, hash } = splitHash(path);
    const version = versions.get(file) ?? null;
    if (version === null && recheck) continue;
    const value = version === null ? path : `${file}?v=${encodeURIComponent(version)}${hash}`;
    if (element.getAttribute(attr) === value) continue;
    element.setAttribute(attr, value);
    if (recheck && MEDIA_SOURCE_ATTRS.has(attr)) reloadEmbed(element);
  }
};

/** 描いた本文の片付けと、ファイルの確認の状態 */
type DrawnBody = {
  /** mdmark の `destroy` */
  destroy: () => void;
  /** 途中の確認を中止する合図。確認していなければ null */
  checking: AbortController | null;
  /** 確認の途中に、次の確認の依頼を受けたか */
  requested: boolean;
};

/** mdmark で描き、まだ片付けていない本文 */
const drawnBodies = new Map<HTMLElement, DrawnBody>();

/** 描いた本文のファイルを確認し、途中に依頼を受けていれば、終えた後に 1 回だけ再確認する */
const startFileCheck = ({ root, body, recheck }: { root: HTMLElement; body: DrawnBody; recheck: boolean }): void => {
  const controller = new AbortController();
  body.checking = controller;
  const timer = setTimeout(() => {
    console.warn(`本文が指すファイルの確認が終わりません。時間切れ: ${describeWaitLimit("file_check_sec")}`);
    controller.abort();
  }, waitLimitMs("file_check_sec"));
  const isCurrent = (): boolean => drawnBodies.get(root) === body;
  void versionFileSources({ root, signal: controller.signal, isCurrent, recheck }).then(() => {
    clearTimeout(timer);
    if (!isCurrent()) return;
    body.checking = null;
    if (!body.requested) return;
    body.requested = false;
    startFileCheck({ root, body, recheck: true });
  });
};

/** 画面にある描いた本文の全てで、本文が指すファイルの再確認を始める（完了は待たない）。確認の途中の本文は、終えた後の 1 回にまとめる */
export const recheckDrawnFiles = (): void => {
  for (const [root, body] of drawnBodies) {
    if (!root.isConnected) continue;
    if (body.checking === null) startFileCheck({ root, body, recheck: true });
    else body.requested = true;
  }
};

/** `renderMarkdown` が描いた要素と、その中へ移した別の描いた要素を片付ける（要素は空になるため、画面から除いた後に呼ぶ）。原文を出した本文・片付けた本文では何もしない */
export const destroyMarkdown = (root: HTMLElement): void => {
  for (const [element, body] of [...drawnBodies].filter(([drawn]) => root.contains(drawn))) {
    drawnBodies.delete(element);
    body.checking?.abort();
    body.destroy();
  }
};

/** 埋め込んだファイルを読み込めなかった理由（`missing` は配信が 404 を返した、`unsupported` はファイルはあるが再生・表示できない） */
type EmbedFailure = "missing" | "unsupported";

/** 読み込めなかった理由ごとの警告の文 */
const EMBED_WARNING_TEXT: Record<EmbedFailure, string> = {
  missing: "ファイルが見つかりません。",
  unsupported: "このファイルはブラウザで再生・表示できない形式です。",
};

/** 埋め込みの要素の後ろに置く、読み込めなかった理由と本文のパスを持つ警告の要素を返す */
export const embedWarning = ({ reason, path }: { reason: EmbedFailure; path: string }): HTMLElement =>
  h({
    tag: "div",
    attrs: { class: "embed-warning", role: "alert" },
    children: [h({ tag: "span", children: [`${EMBED_WARNING_TEXT[reason]}本文のパス: `] }), h({ tag: "code", children: [path] })],
  });

/** 配信へファイルの先頭の 1 バイトを問い合わせ、404 なら `missing`、それ以外の応答と問い合わせの失敗は `unsupported` を返す */
const failureOf = async (src: string): Promise<EmbedFailure> => {
  try {
    const response = await fetch(src, { headers: { Range: "bytes=0-0" } });
    return response.status === 404 ? "missing" : "unsupported";
  } catch {
    return "unsupported";
  }
};

/** 再生のダイアログの `src` と同じファイルを指す再生のボタン。無ければ null */
const openerOf = ({ root, src }: { root: HTMLElement; src: string }): HTMLElement | null => {
  for (const opener of root.querySelectorAll<HTMLElement>(MEDIA_OPENER_SELECTOR)) {
    if (opener.dataset["mediaSrc"] === src) return opener;
  }
  return null;
};

/** `root` の中の `img`・`video`・`audio` が読み込めなかったとき、その要素の後ろに警告を置く（`source` の失敗は親の要素の後ろ、再生のダイアログの中の失敗は再生のボタンの後ろ）。本文のパスは配信のパスに置き換える前の値 */
export const watchEmbedFailures = (root: HTMLElement): void => {
  for (const element of root.querySelectorAll<HTMLElement>("img[src], video[src], audio[src], source[src]")) {
    element.dataset["embedPath"] = element.getAttribute("src") ?? "";
  }
  for (const opener of root.querySelectorAll<HTMLElement>(MEDIA_OPENER_SELECTOR)) {
    opener.dataset["embedPath"] = opener.dataset["mediaSrc"] ?? "";
  }
  root.addEventListener(
    "error",
    (event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      // 再生のダイアログの中の動画・音声の失敗は、同じファイルを指す再生のボタンの後ろに警告を配置する（ダイアログを閉じても残す）
      const opener = target.dataset["embedPath"] === undefined && target.closest(MEDIA_MODAL_SELECTOR) !== null ? openerOf({ root, src: target.getAttribute("src") ?? "" }) : null;
      const source = opener ?? target;
      if (source.dataset["embedPath"] === undefined) return;
      const media = opener ?? (target.tagName === "SOURCE" ? target.parentElement : target);
      if (media === null || embedWarningOf(media) !== null) return;
      const path = source.dataset["embedPath"];
      const failed = target.getAttribute("src") ?? "";
      void failureOf(failed).then((reason) => {
        // 理由を決める間に再確認が URL を替えた要素は、読み込み直している
        if (embedWarningOf(media) !== null || source.getAttribute(opener === null ? "src" : "data-media-src") !== failed) return;
        media.after(embedWarning({ reason, path }));
      });
    },
    true,
  );
};

/** `root` の中の、別のオリジンの `http:`・`https:` を指すリンクを新規タブで開く（`#` で始まるリンク・同じオリジン・解決できないリンクは変えない） */
export const markExternalLinks = (root: HTMLElement): void => {
  for (const anchor of root.querySelectorAll<HTMLAnchorElement>("a[href]")) {
    const href = anchor.getAttribute("href") ?? "";
    if (href.startsWith("#")) continue;
    let url: URL;
    try {
      url = new URL(href, location.href);
    } catch {
      continue;
    }
    if ((url.protocol !== "http:" && url.protocol !== "https:") || url.origin === location.origin) continue;
    anchor.setAttribute("target", "_blank");
    anchor.setAttribute("rel", "noopener noreferrer");
  }
};

/** `section` マーカーの始まり（mdmark と同じく `<!--` の後の空白の有無を問わない） */
const SECTION_MARKER = /<!--\s*section\b/;

/** `section` マーカーで `open: false` を指定した見出しに `SECTION_OPEN_ATTR` を付ける。mdmark は `sections` がオフのときにマーカーを出力に残さないため、オンにした `render` の結果から判定する */
export const markClosedSections = ({ root, source, includes }: { root: HTMLElement; source: string; includes?: Record<string, string> | undefined }): void => {
  // マーカーを持たない本文では描画を追加しない
  if (![source, ...Object.values(includes ?? {})].some((text) => SECTION_MARKER.test(text))) return;
  const html = mdmarkOf().render({ markdown: source, config: { features: { ...MDMARK_FEATURES, sections: true } }, ...(includes === undefined ? {} : { includes }) });
  const drawn = new DOMParser().parseFromString(html, "text/html");
  for (const body of drawn.querySelectorAll('[data-section="closed"]')) {
    const id = body.previousElementSibling?.id ?? "";
    if (id === "") continue;
    for (const heading of root.querySelectorAll(`:is(h1, h2, h3, h4)[id="${CSS.escape(id)}"]`)) {
      // 削除した差分のブロックの中は、今の本文の見出しではない
      if (heading.closest(REMOVED_DIFF_BLOCK) === null) heading.setAttribute(SECTION_OPEN_ATTR, "false");
    }
  }
};

/** 要素の中に、機能を止めた mdmark で Markdown を描く（`table` が真なら表の機能、`sideToc` が真なら右側の目次だけオンにする）。返る `destroy` は `destroyMarkdown` が呼ぶ */
const mountMarkdown = ({ root, markdown, table = false, sideToc = false, base, diffSource, includes, stateKey }: { root: HTMLElement; markdown: string; table?: boolean; sideToc?: boolean; base?: string | undefined; diffSource?: BodyDiffSource | undefined; includes?: Record<string, string> | undefined; stateKey?: string | undefined }): void => {
  const map = mdmarkMapConfig();
  const features = { ...MDMARK_FEATURES, ...(table ? { table: true } : {}), ...(sideToc ? { "side-toc": true } : {}) };
  const diff = diffSource === undefined ? (base === undefined ? {} : { baseMarkdown: base }) : { docId: diffSource.docId, diffMode: "open" as const, diffControls: false, diffSource: diffSourceOf(diffSource) };
  const handle = mdmarkOf().mount({ el: root, markdown, config: { features, labels: { paramCopy: MDMARK_PARAM_COPY_LABEL }, syntax: { url: syntaxUrl() }, media: mdmarkMediaConfig(), ...(map === undefined ? {} : { map }) }, ...diff, ...(includes === undefined ? {} : { includes }), ...(stateKey === undefined ? {} : { documentKey: stateKey }), mediaAutoplay: () => !isMediaBlocked(root) });
  const body: DrawnBody = { destroy: () => handle?.destroy?.(), checking: null, requested: false };
  drawnBodies.set(root, body);
  markClosedSections({ root, source: markdown, includes });
  markExternalLinks(root);
  watchEmbedFailures(root);
  resolveFileSources(root);
  // バージョンを付けた URL を待たずに描き終える
  startFileCheck({ root, body, recheck: false });
  trimBreakNewlines(root);
};

/** 引用の `>` を除いた先が `[!{英字}]` だけの Alert の種類の行（後ろに `-` を許す）。mdmark はこの行の後ろが強制改行だと Alert にしない */
const ALERT_MARKER_LINE = /^[ \t]*(?:>[ \t]*)+\[![A-Za-z]+\]-?[ \t]*$/;

/** `br` の直後の改行の文字を取り除く（mdmark は強制改行を `<br>` と改行の文字で描くので、改行の数え方が `br` の分と二重になる） */
const trimBreakNewlines = (root: HTMLElement): void => {
  for (const br of root.querySelectorAll("br")) {
    const next = br.nextSibling;
    if (next?.nodeType !== Node.TEXT_NODE || !(next.textContent ?? "").startsWith("\n")) continue;
    next.textContent = (next.textContent ?? "").slice(1);
    if (next.textContent === "") next.remove();
  }
};

/** フェンスと字下げのコードの外で、次の行が空行でない行の末尾に空白 2 つを足した Markdown を返す（mdmark は `breaks` を持たないため、段落の中の 1 つの改行を `br` にする。Alert の種類の行は足さない）。行の数は変えない */
export const withHardBreaks = (source: string): string => {
  const lines = source.split("\n");
  // 開いているフェンスの記号と、閉じるのに要る数
  let fence: { symbol: string; count: number } | null = null;
  // 直前の行が空行か字下げのコードの行（字下げのコードを始められる）
  let codeMayStart = true;
  return lines
    .map((line, index) => {
      const stripped = line.replace(/^(?:[ \t]*(?:>|[-*+]|\d+[.)])[ \t]?)*[ \t]*/, "");
      // フェンスの中と、フェンスの行（開く行・閉じる行）はそのまま残す
      if (fence !== null) {
        if (new RegExp(`^${fence.symbol}{${String(fence.count)},}[ \\t]*$`).test(stripped)) fence = null;
        return line;
      }
      const opened = /^(`{3,}|~{3,})/.exec(stripped);
      if (opened !== null) {
        fence = { symbol: opened[1]![0]!, count: opened[1]!.length };
        return line;
      }
      // 字下げのコードの行はそのまま残す
      const indented = codeMayStart && /^( {4}|\t)/.test(line);
      codeMayStart = line.trim() === "" || indented;
      if (indented || line.trim() === "") return line;
      // Alert の種類の行はそのまま残す
      if (ALERT_MARKER_LINE.test(line)) return line;
      // 次の行があり、空白だけの行でなければ強制改行にする
      const next = lines[index + 1];
      return next !== undefined && next.trim() !== "" ? `${line}  ` : line;
    })
    .join("\n");
};

/** Markdown の本文の中の `<!-- html -->` 〜 `<!-- /html -->` の範囲を、本文の中の並びの順にマーカーの行（1 始まり）で返却する。フェンスの中のマーカーは範囲にせず、閉じていない始まりは範囲にしない */
export const embeddedHtmlRanges = (source: string): { open: number; close: number }[] => {
  const ranges: { open: number; close: number }[] = [];
  // 開いているフェンスの記号と、閉じるのに要る数
  let fence: { symbol: string; count: number } | null = null;
  // 開いている範囲の始まりの行
  let open: number | null = null;
  source.split("\n").forEach((line, index) => {
    const stripped = line.replace(/^(?:[ \t]*(?:>|[-*+]|\d+[.)])[ \t]?)*[ \t]*/, "");
    // フェンスの中はマーカーを探さない。閉じる行でフェンスを終える
    if (fence !== null) {
      if (new RegExp(`^${fence.symbol}{${String(fence.count)},}[ \\t]*$`).test(stripped)) fence = null;
      return;
    }
    const opened = /^(`{3,}|~{3,})/.exec(stripped);
    if (opened !== null) {
      fence = { symbol: opened[1]![0]!, count: opened[1]!.length };
      return;
    }
    if (open === null && EMBEDDED_HTML_OPEN_LINE.test(line)) open = index + 1;
    else if (open !== null && EMBEDDED_HTML_CLOSE_LINE.test(line)) {
      ranges.push({ open, close: index + 1 });
      open = null;
    }
  });
  return ranges;
};

/** 箇所の `prefix`・`suffix` に取る文字数の上限（mdmark の `<mdmark-comments>` と同じ） */
export const CONTEXT_CHARS = 32;

/** 箇所の文字に数えない要素（mdmark の `<mdmark-comments>` と同じくコードの中） */
const QUOTE_EXCLUDED = "pre, code";

/** `root` の中の、`QUOTE_EXCLUDED` に入らない文字のノードを順に集め、つないだ文字とノードごとの始まりの位置を返す */
const quoteText = (root: Node): { text: string; nodes: { node: Text; start: number }[] } => {
  const doc = root.ownerDocument ?? (root as Document);
  const nodes: { node: Text; start: number }[] = [];
  let text = "";
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    const excluded = node.parentElement?.closest(QUOTE_EXCLUDED);
    // 除外する要素が `root` の外の祖先なら、除外しない
    if (excluded !== null && excluded !== undefined && root.contains(excluded)) continue;
    nodes.push({ node, start: text.length });
    text += node.data;
  }
  return { text, nodes };
};

/** 範囲の端を、`quoteText` の文字の中の位置にする。除外した文字のノードと要素の中の位置は、その位置より後ろで最初の文字のノードの始まりにする */
const positionOf = ({ collected, container, offset }: { collected: ReturnType<typeof quoteText>; container: Node; offset: number }): number => {
  const hit = collected.nodes.find(({ node }) => node === container);
  if (hit !== undefined) return hit.start + offset;
  const doc = container.ownerDocument ?? (container as Document);
  const point = doc.createRange();
  point.setStart(container, offset);
  point.collapse(true);
  const after = collected.nodes.find(({ node }) => point.comparePoint(node, 0) > 0);
  return after === undefined ? collected.text.length : after.start;
};

/** 選んだ範囲と、前後の文字を取る要素から、コードの中の文字を数えずに選んだ文字と前後の文字を作る。選んだ文字が空白だけなら null */
const quoteOf = ({ range, container }: { range: Range; container: Node }): { quote: string; prefix: string; suffix: string } | null => {
  const collected = quoteText(container);
  let start = positionOf({ collected, container: range.startContainer, offset: range.startOffset });
  let end = positionOf({ collected, container: range.endContainer, offset: range.endOffset });
  // 選んだ文字の前後の空白を落とし、落とした分だけ位置をずらす
  const raw = collected.text.slice(start, end);
  start += raw.length - raw.trimStart().length;
  end -= raw.length - raw.trimEnd().length;
  // 文が空白だけ（コードの中だけの選択を含む）
  if (end <= start) return null;
  return {
    quote: collected.text.slice(start, end),
    prefix: collected.text.slice(Math.max(0, start - CONTEXT_CHARS), start).trimStart(),
    suffix: collected.text.slice(end, end + CONTEXT_CHARS).trimEnd(),
  };
};

/** 選択の端から、最も近い本文の要素（`.md`）を返す（無ければ null） */
const bodyElement = (node: Node): Element | null => {
  const element = node instanceof Element ? node : node.parentElement;
  return element?.closest(".md") ?? null;
};

/** 選んだ範囲を、選んだ文字と同じ本文・値の欄の前後の文字の箇所にする。値の欄の中なら値の箇所、本文の中なら本文の箇所。空の選択・本文と値の外・またぐ選択は null */
export const selectionLocation = (range: Range): Location | null => {
  if (range.collapsed) return null;
  // 始点と終点が同じ値の中: 値の箇所
  const startKey = keyElement(range.startContainer);
  if (startKey !== null && startKey === keyElement(range.endContainer)) {
    const quoted = quoteOf({ range, container: startKey });
    return quoted === null ? null : { kind: "value", key: startKey.getAttribute(VALUE_KEY_ATTR) ?? "", ...quoted };
  }
  // 始点と終点が同じ本文の中: 本文の箇所
  const startBody = bodyElement(range.startContainer);
  if (startKey !== null || startBody === null || startBody !== bodyElement(range.endContainer)) return null;
  const quoted = quoteOf({ range, container: startBody });
  return quoted === null ? null : { kind: "body", ...quoted };
};

/** HTML の本文の枠の中で選んだ範囲を、枠の文書の `body` の前後の文字の本文の箇所にする。空の選択は null */
export const htmlSelectionLocation = (range: Range): Location | null => {
  if (range.collapsed) return null;
  const doc = range.startContainer.ownerDocument ?? (range.startContainer as Document);
  const quoted = quoteOf({ range, container: doc.body });
  return quoted === null ? null : { kind: "body", ...quoted };
};

/** 箇所を比べる前に除外する文字か（空白と、`<mdmark-comments>` の `matchIgnore` に指定する記号） */
const ignoredInMatch = (char: string): boolean => /\s/.test(char) || COMMENT_MATCH_IGNORE.includes(char);

/** 文字列から、箇所を比べる前に除外する文字を除外する */
const matchText = (text: string): string => Array.from(text).filter((char) => !ignoredInMatch(char)).join("");

/** `root` の描いた文字（コードの中を除く）から箇所の範囲を探す。前後の文字と選んだ文字をつないだ文字が見つかればその中の選んだ文字の範囲、見つからなければ選んだ文字がちょうど 1 か所だけ現れるときその範囲。決まらなければ null */
export const findQuoteRange = ({ root, loc }: { root: Node; loc: Location }): Range | null => {
  const doc = root.ownerDocument ?? (root as Document);
  // 除外した後の 1 文字ごとの、文字のノードとその中の位置（コードの中の文字は数えない）
  const points: { node: Text; offset: number }[] = [];
  let joined = "";
  for (const { node } of quoteText(root).nodes) {
    const data = node.data;
    for (let offset = 0; offset < data.length; offset += 1) {
      const char = data[offset]!;
      if (ignoredInMatch(char)) continue;
      points.push({ node, offset });
      joined += char;
    }
  }
  const quote = matchText(loc.quote);
  // 選んだ文字が空
  if (quote === "") return null;
  const prefix = matchText(loc.prefix);
  const withContext = joined.indexOf(prefix + quote + matchText(loc.suffix));
  let start = withContext < 0 ? -1 : withContext + prefix.length;
  // 前後の文字が合わない: 選んだ文字がちょうど 1 か所だけ現れるときだけ決める
  if (start < 0) {
    const first = joined.indexOf(quote);
    if (first < 0 || joined.indexOf(quote, first + 1) >= 0) return null;
    start = first;
  }
  const head = points[start]!;
  const tail = points[start + quote.length - 1]!;
  const range = doc.createRange();
  range.setStart(head.node, head.offset);
  range.setEnd(tail.node, tail.offset + 1);
  return range;
};

/** 示す箇所のブロックの要素 */
const HIGHLIGHT_BLOCKS = "p, li, td, th, dt, dd, pre, blockquote, h1, h2, h3, h4, h5, h6, figure, tr, div";

/** 箇所の範囲の始まりを含む最も内側のブロックの要素を返す（無ければ null） */
export const highlightBlockOf = (range: Range): Element | null => {
  const start = range.startContainer;
  const element = start instanceof Element ? start : start.parentElement;
  return element?.closest(HIGHLIGHT_BLOCKS) ?? element;
};

/** HTML の本文の枠の中のリンクのうち、新しいタブで開く URL のスキーム（`URL` の `protocol` の形） */
const HTML_LINK_OPEN_SCHEMES: readonly string[] = ["http:", "https:", "mailto:"];

/** HTML の本文のリンクの扱い。新しいタブで開く URL・送る先の要素の `id`・何もしない */
type HtmlLinkAction = { kind: "open"; url: string } | { kind: "anchor"; id: string } | { kind: "none" };

/** HTML の本文の枠の中のリンクの `href`（書かれたままの値）から、新しいタブで開く・本文の中の場所まで送る・何もしないのどれかを決める */
export const htmlLinkAction = (href: string): HtmlLinkAction => {
  const value = href.trim();
  // `#` で始まる: 本文の中の場所を指す。`#` の後ろを戻した id を送り先にする
  if (value.startsWith("#")) {
    const encoded = value.slice(1);
    let id = encoded;
    try {
      id = decodeURIComponent(encoded);
    } catch {
      // 戻せない（`%` の後ろが不正）ときは、書かれたままを id にする
    }
    return id === "" ? { kind: "none" } : { kind: "anchor", id };
  }
  // それだけで絶対の URL として読めない（相対の URL）
  if (!URL.canParse(value)) return { kind: "none" };
  const url = new URL(value);
  // 開くスキーム以外（`javascript:`・`data:`・`file:` ほか）
  if (!HTML_LINK_OPEN_SCHEMES.includes(url.protocol)) return { kind: "none" };
  return { kind: "open", url: url.href };
};

/** 選択の端から、値のキーのパスを持つ最も近い要素を返す（無ければ null） */
const keyElement = (node: Node): Element | null => {
  const element = node instanceof Element ? node : node.parentElement;
  return element?.closest(`[${VALUE_KEY_ATTR}]`) ?? null;
};

/** 埋め込んだ HTML の範囲の外のコードブロックの `pre`（子に `code` を持つもの）のうち、mdmark が `tabindex` を付けていない字下げのコードブロックを、キーボードのフォーカスで止まり横に送れる要素にする（mdmark が付けた「コード: {言語}」は残す。範囲の中の `pre` は書いた HTML のまま） */
const focusCodeBlocks = (root: HTMLElement): void => {
  for (const pre of root.querySelectorAll("pre")) {
    if (pre.hasAttribute("tabindex") || pre.querySelector(":scope > code") === null || pre.closest(`.${EMBEDDED_HTML_CLASS}`) !== null) continue;
    for (const [name, value] of Object.entries(CODE_BLOCK_ATTRS)) pre.setAttribute(name, value);
  }
};

/** コードブロックの `code` を包む、置き換える単位の要素（mdmark のバーを持つ `.mdmark-code` の入れ物。無ければ `pre`） */
const codeBlockOf = (code: Element): Element => code.closest(".mdmark-code") ?? code.closest("pre") ?? code;

/** 本文の Markdown を mdmark で描いた要素にする（mdmark が描くときに無害化する）。ブロックに元の行の印を付け、mermaid のコードブロックは図の入れ物に、`html` のコードブロックは HTML の本文の枠の入れ物に置き換え、表は `table`（省くと真）のとき mdmark の表の機能で描く */
export const renderMarkdown = ({ source, table, sideToc, base, diffSource, includes, host, stateKey }: { source: string; table?: boolean; sideToc?: boolean; base?: string; diffSource?: BodyDiffSource; includes?: Record<string, string>; host?: HTMLElement; stateKey?: string }): HTMLElement => {
  const root = h({ tag: "div", attrs: { class: "md" } });
  const missing = missingLibraries(["mdmark"]);
  const hasDiagram = source.includes("```mermaid");
  /** 通知と原文を出す */
  const raw = (names: string[]): HTMLElement => {
    root.replaceChildren(libraryNotice({ names, what: "本文" }), h({ tag: "pre", attrs: { class: "md-raw" }, children: [source] }));
    return root;
  };
  // mdmark が読み込めていない
  if (missing.length > 0) {
    const names: string[] = [...missing];
    if (hasDiagram && missingLibraries(["mermaid"]).length > 0) names.push("mermaid");
    return raw(names);
  }
  // mdmark は描くときに無害化する（記録は利用者のもの）。`mount` が例外を投げたとき（部品を差し替えられないタグの mdmark で map を描いたときなど）は、読み込めていないときと同じにする
  try {
    // 文書に入った host に配置してから描く（mdmark の右側の目次が、本文の区画のスクロールの入れ物を探せるようにする）
    host?.append(root);
    mountMarkdown({ root, markdown: source, table: table !== false, sideToc: sideToc === true, base, diffSource, includes, stateKey });
  } catch {
    destroyMarkdown(root);
    return raw(["mdmark"]);
  }
  convertSourceLines({ root, source });
  // 埋め込んだ HTML の範囲は `data-source-line` を持たないので、本文の中の n 番目の範囲に、n 番目の範囲のマーカーの行を持たせる（範囲の中の要素には行のマーカーを付けない）
  const ranges = embeddedHtmlRanges(source);
  root.querySelectorAll(`.${EMBEDDED_HTML_CLASS}`).forEach((element, order) => {
    const range = ranges[order];
    if (range === undefined) return;
    element.setAttribute(HTML_OPEN_ATTR, String(range.open));
    element.setAttribute(HTML_CLOSE_ATTR, String(range.close));
  });
  // mermaid のコードブロックを、原文を持つ図の入れ物（拡大・Raw・コピーの道具つき）に置き換える（埋め込んだ HTML の範囲と、mdmark の map の部品が原文を読み込む map の範囲の外だけ）
  for (const code of root.querySelectorAll("code.language-mermaid")) {
    if (code.closest(`.${EMBEDDED_HTML_CLASS}, .${MAP_CLASS}`) !== null) continue;
    const original = code.textContent;
    const figure = h({
      tag: "figure",
      attrs: { class: "diagram" },
      children: [
        h({
          tag: "div",
          attrs: { class: "dg-tools" },
          children: [
            h({
              tag: "button",
              attrs: { class: "icon-btn", type: "button", "data-act": "diagram-zoom", "aria-label": "図を拡大表示", "data-tooltip": "拡大表示" },
              children: [markupIcon("expand")],
            }),
            h({
              tag: "button",
              attrs: { class: "btn ghost", type: "button", "data-act": "diagram-raw", "aria-pressed": "false" },
              children: ["Raw"],
            }),
            h({
              tag: "button",
              attrs: { class: "icon-btn", type: "button", "data-act": "diagram-copy", "aria-label": "原文をコピー", "data-tooltip": "コピー" },
              children: [markupIcon("copy")],
            }),
          ],
        }),
        h({ tag: "div", attrs: { class: "mermaid", [DIAGRAM_SOURCE_ATTR]: original } }),
        h({ tag: "pre", attrs: { class: "dg-raw", hidden: true }, children: [original] }),
      ],
    });
    codeBlockOf(code).replaceWith(figure);
  }
  // html のコードブロックを、原文と元の行のマーカーを持つ HTML の本文の枠の入れ物に置き換える（枠を描くのは詳細の画面。埋め込んだ HTML の範囲の外だけ）
  for (const code of root.querySelectorAll("code.language-html")) {
    if (code.closest(`.${EMBEDDED_HTML_CLASS}`) !== null) continue;
    const target = codeBlockOf(code);
    const block = h({
      tag: "div",
      attrs: { class: HTML_BLOCK_CLASS, [DIAGRAM_SOURCE_ATTR]: code.textContent },
    });
    const line = target.getAttribute(LINE_ATTR) ?? code.closest("pre")?.getAttribute(LINE_ATTR) ?? null;
    if (line !== null) block.setAttribute(LINE_ATTR, line);
    target.replaceWith(block);
  }
  focusCodeBlocks(root);
  return root;
};

/** 見出しの文言から、見出しを指す名前を作る（前後の空白を除き、間の空白の並びを `-` 1 つにする。同じ名前の 2 つ目から `-1`・`-2` を続ける）。`seen` は同じ本文でこれまでに作った名前 → 出た回数で、呼ぶたびに書き換える */
const headingSlug = ({ text, seen }: { text: string; seen: Map<string, number> }): string => {
  const base = text.trim().replace(/\s+/g, "-");
  const count = seen.get(base) ?? 0;
  seen.set(base, count + 1);
  return count === 0 ? base : `${base}-${String(count)}`;
};

/** 今のハッシュの `id`・`h` を替えた URL のハッシュ（キーボードとリンクのコピーで使用するリンク先。押したときは使用する側の移動に替える） */
export const hashWith = ({ id, heading }: { id?: string; heading: string | null }): string => {
  const params = new URLSearchParams(location.hash.replace(/^#/, ""));
  if (id !== undefined) params.set("id", id);
  if (heading === null) params.delete("h");
  else params.set("h", heading);
  return `#${params.toString()}`;
};

/** 「描いた結果（変更前）」「描いた結果（変更後）」の入れ物のセレクター */
const RANGE_BEFORE = `[${RANGE_VIEW_ATTR}="before"]`;
const RANGE_AFTER = `[${RANGE_VIEW_ATTR}="after"]`;

/** 見出しの名前の、番号を除いた部分 */
const headingBase = (heading: HTMLElement): string => headingSlug({ text: heading.textContent, seen: new Map() });

/** 見出しと名前の組。今の本文の見出しを文書の順に数え、差分で削除したブロックの見出しは除く。範囲の変更前の見出しは、変更後の同じ見出しと同じ名前にし、変更前にのみある見出しは今の本文の数に続く番号にする */
const headingNames = (root: HTMLElement): Map<HTMLElement, string> => {
  const names = new Map<HTMLElement, string>();
  const seen = new Map<string, number>();
  const headings = [...root.querySelectorAll<HTMLElement>(HEADING_SELECTOR)].filter((heading) => heading.closest(REMOVED_DIFF_BLOCK) === null);
  for (const heading of headings) {
    if (heading.closest(RANGE_BEFORE) === null) names.set(heading, headingSlug({ text: heading.textContent, seen }));
  }
  for (const range of root.querySelectorAll(`.${RANGE_DIFF_CLASS}`)) {
    // 変更後の見出しのうち、まだ変更前の見出しと対にしていないもの
    const after = [...range.querySelectorAll<HTMLElement>(`${RANGE_AFTER} :is(${HEADING_SELECTOR})`)];
    for (const heading of range.querySelectorAll<HTMLElement>(`${RANGE_BEFORE} :is(${HEADING_SELECTOR})`)) {
      const position = after.findIndex((one) => headingBase(one) === headingBase(heading));
      const [same] = position === -1 ? [] : after.splice(position, 1);
      names.set(heading, (same === undefined ? undefined : names.get(same)) ?? headingSlug({ text: heading.textContent, seen }));
    }
  }
  return names;
};

/** 描いた本文の見出しに、見出しを指す名前（`data-heading`）と右の # のリンクを付け、本文の中の `#見出し` のリンクをその見出しへの移動に、`#diff=` のリンクをまとまりを通知するリンクにする。押したときは既定の動作を止め、見出しの名前を `onHeading` に、`diff` の値を `onChangeSet` に通知する */
export const linkHeadings = ({
  root,
  onHeading,
  onChangeSet,
}: {
  root: HTMLElement;
  onHeading: (slug: string) => void;
  onChangeSet: (id: string) => void;
}): void => {
  // 本文の中の `[文言](#...)` のリンク（# のリンクを追加する前の分）。`diff` の引数を持つものはまとまりのリンク、持たないものは見出しのリンクで、同じ名前の見出しがあるときだけ通知し、無ければ何もしない
  const bodyLinks = [...root.querySelectorAll<HTMLAnchorElement>("a[href^='#']")];
  for (const [heading, slug] of headingNames(root)) {
    const text = heading.textContent;
    heading.dataset["heading"] = slug;
    heading.append(
      h({
        tag: "a",
        attrs: {
          class: "h-link",
          href: hashWith({ heading: slug }),
          "aria-label": `見出し「${text.trim()}」へのリンク`,
          onclick: (event: Event) => {
            event.preventDefault();
            onHeading(slug);
          },
        },
        children: [markupIcon("hash")],
      }),
    );
  }
  for (const link of bodyLinks) {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      const raw = (link.getAttribute("href") ?? "").slice(1);
      // まとまりのリンク: 見出しとしては扱わない。空・`since`・`pending` は通知しない（記録にあるまとまりかは使用する側が確認する）
      const changeSet = new URLSearchParams(raw).get("diff");
      if (changeSet !== null) {
        if (changeSet !== "" && changeSet !== "since" && changeSet !== "pending") onChangeSet(changeSet);
        return;
      }
      let decoded = raw;
      try {
        decoded = decodeURIComponent(raw);
      } catch {
        // 戻せない文字列は、そのまま見出しの名前として探す
      }
      const slug = headingSlug({ text: decoded, seen: new Map() });
      if (root.querySelector(`[data-heading="${CSS.escape(slug)}"]`) !== null) onHeading(slug);
    });
  }
};

/** 英数字だけの単語か（前後が英数字のときと、後ろが `-` と数字のとき（`API-2` の `API`）はマーカーにしない） */
const ALPHANUMERIC_WORD = /^[A-Za-z0-9]+$/;

/** 本文のマーカーに適用する項目の種類と照合の性質（一致した項目とツールチップの並びもこの順） */
export const MARK_KINDS: readonly { kind: Kind; mark: KindMark }[] = KIND_KEYS.flatMap((kind) => {
  const { mark } = KIND_SPECS[kind].view;
  return mark === null ? [] : [{ kind, mark }];
}).sort((a, b) => a.mark.priority - b.mark.priority);

/** マーカーから項目へ直接移る種類か（ほかの種類にも一致したマーカーはツールチップで移る先を選ぶ） */
const isDirectLink = (kind: Kind | undefined): boolean => kind !== undefined && KIND_SPECS[kind].view.mark?.direct_link === true;

/** 差分を描いた本文の、削除したブロック（中の単語と ID にはマーカーとリンクを付けない） */
const REMOVED_DIFF_BLOCK = '.mdmark-diff-block[data-kind="del"]';

/** マーカーを適用しない祖先（`pre`・インラインコード・図・リンク・ボタン・見出しの中。インラインコードは中身がちょうど単語のときだけ `code` ごと適用する） */
const UNMARKED_ANCESTORS = `pre, code, figure, a, button, svg, .mermaid, h1, h2, h3, h4, h5, h6, ${REMOVED_DIFF_BLOCK}`;

/** 本文の中の、用語のマーカーの対象になる文字のノード（祖先が `UNMARKED_ANCESTORS` でなく、本文のブロック `block` 自身の行を持つもの）を文書の順に返却する */
const markableTextNodes = (block: Element): Text[] => {
  const own = block.classList.contains(EMBEDDED_HTML_CLASS);
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) => {
      const parent = node.parentElement;
      if (parent === null || parent.closest(UNMARKED_ANCESTORS) !== null) return NodeFilter.FILTER_REJECT;
      // 入れ子のブロック（リストの項目の中のリストの項目など）の文字は、そのブロックの行に任せる
      if (!own && parent.closest(`[${LINE_ATTR}]`) !== block) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) nodes.push(node as Text);
  return nodes;
};

/** 本文の 1 つの一致。`line` は 1 始まりの行、`start`・`end` は行の中の位置、`ids` は一致した項目の ID（用語 → 資料 → 調査の順） */
type TermMatch = { line: number; start: number; end: number; ids: string[] };

/** 用語のタイトルと別名・資料と調査のエイリアスの単語ごとの項目の ID と、本文の行での一致を文書の順に返却する。`linkBody` と `bodyReferenceKey` が同じ一致を使用する */
const termMatchesOf = ({ source, index, selfId }: { source: string; index: RecordIndex; selfId: string }): { byWord: Map<string, string[]>; matches: TermMatch[] } => {
  // 単語 → 一致した項目の ID（用語 → 資料 → 調査の順）。項目自身・取り下げた資料と調査・空の単語は対象にしない
  const byWord = new Map<string, string[]>();
  for (const { kind, mark } of MARK_KINDS) {
    for (const item of index.data[kind]) {
      if (item.id === selfId || (!mark.include_withdrawn && item.withdrawn === true)) continue;
      const words = mark.words === "title_and_aliases" ? [item.title, ...(item.aliases ?? [])] : (item.aliases ?? []);
      // 同じ項目の同じ単語（用語のタイトルと同じ別名を含む）は 1 つにまとめる
      for (const word of new Set(words.map((value) => value.trim()).filter((value) => value !== ""))) {
        byWord.set(word, [...(byWord.get(word) ?? []), item.id]);
      }
    }
  }
  // 本文の単語の位置を mdmark に求める。単語ごとの用語（`meaning` が空だと照合しない）と、本文と単語そのものの文書を引き渡す
  const words = [...byWord.keys()];
  if (words.length === 0) return { byWord, matches: [] };
  const documents: Record<string, string> = { "self.md": source };
  const docs = [{ id: "self", path: "self.md", title: "self" }];
  words.forEach((word, order) => {
    documents[`w${String(order)}.md`] = word;
    docs.push({ id: `w${String(order)}`, path: `w${String(order)}.md`, title: `w${String(order)}` });
  });
  const terms = words.map((word, order) => ({ id: `W-${String(order)}`, term: word, meaning: word }));
  const { byDocument } = mdmarkOf().collectMatches({ index: { docs, terms }, documents });
  // 正規化の後に同じになる単語は、まとまる先の用語に項目の ID をまとめる（用語 → 資料 → 調査の順）
  const merged = new Map<string, string[]>();
  words.forEach((word, order) => {
    const hit = byDocument[`w${String(order)}`]?.find((match) => match.line === 1 && match.start === 0 && match.end === word.length);
    if (hit === undefined) return;
    merged.set(hit.id, [...(merged.get(hit.id) ?? []), ...(byWord.get(word) ?? [])]);
  });
  for (const [id, ids] of merged) {
    const unique = [...new Set(ids)];
    const rank = (itemId: string): number => MARK_KINDS.findIndex((entry) => entry.kind === index.byId.get(itemId)?.kind);
    merged.set(id, unique.sort((a, b) => rank(a) - rank(b)));
  }
  const matches = (byDocument["self"] ?? []).flatMap(({ id, line, start, end }) => {
    const ids = merged.get(id);
    return ids === undefined ? [] : [{ line, start, end, ids }];
  });
  return { byWord, matches: matches.sort((a, b) => a.line - b.line || a.start - b.start) };
};

/** インラインコードと HTML の `code` の中身 */
const INLINE_CODE = /(?<!`)(`+)(?!`)(?<markdown>.+?)(?<!`)\1(?!`)|<code\b[^>]*>(?<html>[^<]*)<\/code>/g;

/** 再描画の要否を判定するために、`linkBody` がリンクとマーカーにするもの（本文・取り込み先・比較元の ID とインラインコードの単語、本文の単語の一致）を 1 つの文字列にまとめる。ツールチップが出す時に参照するタイトル・状態・意味は含めない。mdmark を読み込めていなければ空文字列 */
export const bodyReferenceKey = ({
  source,
  includes = {},
  base,
  index,
  selfId,
  threads,
}: {
  source: string;
  includes?: Record<string, string> | undefined;
  base?: string | undefined;
  index: RecordIndex;
  selfId: string;
  threads: LookupThread | null;
}): string => {
  if (missingLibraries(["mdmark"]).length > 0) return "";
  const text = [source, ...Object.values(includes), ...(base === undefined ? [] : [base])].join("\n");
  const isLinked = (id: string): boolean => (id.startsWith("TH-") ? threads !== null && resolveThreadId({ id, threads }) !== null : id !== selfId && index.byId.has(id));
  const linked = new Set([...text.matchAll(RECORD_ID_PATTERN)].map(([id]) => id).filter(isLinked));
  const { byWord, matches } = termMatchesOf({ source, index, selfId });
  const codes = new Set([...text.matchAll(INLINE_CODE)].map(({ groups }) => (groups?.["markdown"] ?? groups?.["html"] ?? "").trim()));
  return JSON.stringify([[...linked], matches, [...codes].flatMap((word) => (byWord.has(word) ? [[word, byWord.get(word)]] : []))]);
};

/** 描いた本文の文中（埋め込んだ HTML の範囲の中を含む）の、用語集の用語のタイトルと別名、資料・調査のエイリアスをマーカーに、記録にある項目の ID をリンクにする。単語の一致と一致の前の正規化は mdmark の `collectMatches` に任せる。`pre`・図・リンク・見出しの中は飛ばし、インラインコードは中身がちょうど単語か ID のときだけ適用する。押したときは既定の動作を止め、ID のリンクと用語 1 件だけに一致したマーカーはその項目の ID を `onOpen` に通知する（用語 2 件以上か、資料・調査にも一致したマーカーは通知せず、ツールチップを残す使用する側に任せる） */
export const linkBody = ({
  root,
  index,
  selfId,
  onOpen,
  source,
  threads = null,
  onOpenThread,
}: {
  root: HTMLElement;
  index: RecordIndex;
  selfId: string;
  onOpen: (id: string) => void;
  source: string;
  threads?: LookupThread | null;
  onOpenThread?: OpenThread;
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
}): void => {
  const { byWord, matches } = termMatchesOf({ source, index, selfId });
  // 項目のマーカーと、押したときの動き。用語 2 件以上か、資料・調査にも一致したマーカーは、ツールチップの中のリンクで移る先を選ぶ
  const termMark = ({ text, ids }: { text: string; ids: string[] }): HTMLElement => {
    const multi = ids.length > 1 || ids.some((id) => !isDirectLink(index.byId.get(id)?.kind));
    return h({
      tag: "a",
      attrs: {
        class: "term",
        href: hashWith({ id: ids[0]!, heading: null }),
        "data-id": ids[0]!,
        "data-ids": ids.join(" "),
        onclick: (event: Event) => {
          event.preventDefault();
          if (!multi) onOpen(ids[0]!);
        },
      },
      children: [text],
    });
  };
  const idMark = (id: string): HTMLElement =>
    h({
      tag: "a",
      attrs: {
        class: "idref",
        href: hashWith({ id, heading: null }),
        "data-id": id,
        onclick: (event: Event) => {
          event.preventDefault();
          onOpen(id);
        },
      },
      children: [id],
    });
  // 文字のノードの中の [開始, 終了) を、マーカーに置き換える
  const replaceRanges = ({ node, ranges }: { node: Text; ranges: { start: number; end: number; mark: HTMLElement }[] }): void => {
    const text = node.data;
    const parts: (Node | string)[] = [];
    let last = 0;
    for (const range of ranges) {
      parts.push(text.slice(last, range.start), range.mark);
      last = range.end;
    }
    parts.push(text.slice(last));
    node.replaceWith(...parts.filter((part) => part !== ""));
  };

  if (matches.length > 0) {
    // 一致が属するブロック（埋め込んだ HTML の範囲の中の行は範囲、それ以外は行を含む最も後の `data-line-start` の要素）
    const lines = source.split("\n");
    const lineBlocks = [...root.querySelectorAll(`[${LINE_ATTR}]`)];
    const rangeBlocks = [...root.querySelectorAll(`.${EMBEDDED_HTML_CLASS}[${HTML_OPEN_ATTR}]`)];
    const blockOfLine = (line: number): Element | null => {
      const range = rangeBlocks.find((element) => Number(element.getAttribute(HTML_OPEN_ATTR)) <= line && line <= Number(element.getAttribute(HTML_CLOSE_ATTR)));
      if (range !== undefined) return range;
      let found: Element | null = null;
      let foundLine = 0;
      for (const element of lineBlocks) {
        const start = Number(element.getAttribute(LINE_ATTR));
        if (start <= line && start >= foundLine) {
          found = element;
          foundLine = start;
        }
      }
      return found;
    };
    // ブロックごとの、マーカーの対象になる文字のノードと、前の一致の後ろの位置
    const cursors = new Map<Element, { nodes: Text[]; at: number; offset: number }>();
    const planned = new Map<Text, { start: number; end: number; mark: HTMLElement }[]>();
    for (const match of matches) {
      const block = blockOfLine(match.line);
      if (block === null) continue;
      const original = (lines[match.line - 1] ?? "").slice(match.start, match.end);
      let cursor = cursors.get(block);
      if (cursor === undefined) {
        cursor = { nodes: markableTextNodes(block), at: 0, offset: 0 };
        cursors.set(block, cursor);
      }
      // 前の一致の後ろから、元の単語を探す。英数字だけの単語は、前後が英数字のときと、後ろが `-` と数字のときはマーカーにせず、次の出現を探す
      const alphanumeric = ALPHANUMERIC_WORD.test(original);
      search: for (let at = cursor.at; at < cursor.nodes.length; at += 1) {
        const node = cursor.nodes[at]!;
        for (let found = node.data.indexOf(original, at === cursor.at ? cursor.offset : 0); found !== -1; found = node.data.indexOf(original, found + 1)) {
          const before = node.data[found - 1] ?? "";
          const after = node.data.slice(found + original.length, found + original.length + 2);
          if (alphanumeric && (/[A-Za-z0-9]/.test(before) || /^[A-Za-z0-9]/.test(after) || /^-[0-9]/.test(after))) continue;
          cursor.at = at;
          cursor.offset = found + original.length;
          const ranges = planned.get(node) ?? [];
          ranges.push({ start: found, end: found + original.length, mark: termMark({ text: original, ids: match.ids }) });
          planned.set(node, ranges);
          break search;
        }
      }
    }
    for (const [node, ranges] of planned) replaceRanges({ node, ranges });
  }

  // インラインコードは、中身が前後の空白を除いてちょうど単語のときだけ適用する（パスや識別子の一部には付けない）
  for (const code of root.querySelectorAll("code")) {
    if (code.closest("pre, figure, a, button, h1, h2, h3, h4, h5, h6") !== null) continue;
    const only = code.childNodes.length === 1 && code.firstChild?.nodeType === Node.TEXT_NODE ? (code.firstChild as Text) : null;
    const ids = only === null ? undefined : byWord.get(only.data.trim());
    if (only === null || ids === undefined) continue;
    only.replaceWith(termMark({ text: only.data.trim(), ids }));
  }

  // スレッドの ID と書き込みの ID のリンク（記録にあるスレッドと書き込みだけ）
  const threadMark = ({ text, threadId, postId }: { text: string; threadId: string; postId: string | null }): HTMLElement =>
    h({
      tag: "a",
      attrs: {
        class: "idref",
        href: "#",
        "data-thread": threadId,
        "data-post": postId,
        onclick: (event: Event) => {
          event.preventDefault();
          onOpenThread?.({ threadId, postId });
        },
      },
      children: [text],
    });
  // 項目の ID は、記録にあるものだけをリンクにする（コードの中は、中身がちょうど ID のときだけ）
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) =>
      node.parentElement?.closest(`pre, figure, a, button, svg, .mermaid, h1, h2, h3, h4, h5, h6, ${REMOVED_DIFF_BLOCK}`) !== null
        ? NodeFilter.FILTER_REJECT
        : NodeFilter.FILTER_ACCEPT,
  });
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) nodes.push(node as Text);
  for (const node of nodes) {
    const text = node.data;
    const inCode = node.parentElement?.closest("code") !== null;
    const ranges: { start: number; end: number; mark: HTMLElement }[] = [];
    // 部品『記録の文字』と同じ判定で ID を見つける。スレッドの ID は記録にあるスレッド・書き込みだけをリンクにする
    for (const match of text.matchAll(RECORD_ID_PATTERN)) {
      const id = match[0];
      const start = match.index;
      // コードの一部はそのままにする
      if (inCode && text.trim() !== id) continue;
      if (id.startsWith("TH-")) {
        const target = threads === null ? null : resolveThreadId({ id, threads });
        if (target !== null) ranges.push({ start, end: start + id.length, mark: threadMark({ text: id, ...target }) });
        continue;
      }
      // 記録に無い ID・項目自身の ID は、そのままにする
      if (!index.byId.has(id) || id === selfId) continue;
      ranges.push({ start, end: start + id.length, mark: idMark(id) });
    }
    if (ranges.length > 0) replaceRanges({ node, ranges });
  }
};

/** 用語のツールチップの要素の id（用語のマーカーの `aria-describedby` が指す） */
export const TERM_TIP_ID = "term-tip";

/** mermaid を初期化したときの、背景の色（変わったら再初期化する） */
let initializedFor: string | null = null;

/** 図の ID を作る連番 */
let diagramCounter = 0;

/** 直前の `renderDiagrams` で描いた・コピーした図（記法 → mermaid の出力と、その SVG の ID） */
let lastDrawn = new Map<string, { svg: string; id: string }>();

/** 図の ID を新規に振る */
const nextDiagramId = (): string => {
  return `mindmap-diagram-${String((diagramCounter += 1))}`;
};

/** 色の値をトークンから引く */
const token = (name: string): string => {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
};

/** 初めて描くとき（と、テーマが変わったとき）に、トークンの色で mermaid を初期化する */
const initializeMermaid = (): void => {
  // 初めて描くとき（と、テーマが変わったとき）に、トークンの色で初期化する
  const surface = token("--surface");
  if (initializedFor !== surface) {
    // 図の変数 → 色のトークン（トークンが無い文書では、mermaid の既定の色に任せる）
    const colorTokens: Record<string, string> = {
      background: "--surface",
      primaryColor: "--surface-2",
      primaryTextColor: "--text",
      primaryBorderColor: "--mantine-color-default-border",
      secondaryColor: "--surface-2",
      tertiaryColor: "--surface",
      lineColor: "--text-2",
      textColor: "--text",
      edgeLabelBackground: "--surface",
      clusterBkg: "--surface-2",
      clusterBorder: "--mantine-color-default-border",
    };
    const themeVariables = Object.fromEntries(
      Object.entries(colorTokens)
        .map(([variable, name]) => [variable, token(name)] as const)
        .filter(([, color]) => color !== ""),
    );
    mermaidOf().initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      fontFamily: "Noto Sans JP, sans-serif",
      themeVariables,
    });
    initializedFor = surface;
    // 旧テーマの色で描いた SVG は再利用しない
    lastDrawn = new Map();
  }
};

/** 記法を mermaid で SVG に描いて返却する（画面には出さない）。mermaid が読み込めていないか、描けないときは null */
export const renderDiagramSvg = async (source: string): Promise<SVGElement | null> => {
  if (missingLibraries(["mermaid"]).length > 0) return null;
  initializeMermaid();
  const id = nextDiagramId();
  try {
    const { svg } = await mermaidOf().render(id, source);
    const holder = document.createElement("template");
    holder.innerHTML = svg;
    return holder.content.firstElementChild as SVGElement;
  } catch {
    // 描けなかった図: mermaid が body に残した作業用の要素を削除する
    document.getElementById(`d${id}`)?.remove();
    document.getElementById(id)?.remove();
    return null;
  }
};

/** 要素の中の図の入れ物を、mermaid の読み込みを待ってから SVG に描く。描けない図は原文を残し、ほかの図は続ける */
export const renderDiagrams = async (root: HTMLElement): Promise<void> => {
  // mermaid のコードブロックから作った図の入れ物だけ（mdmark のファイルツリー・CSV の表も data-source を持つ）
  const containers = [...root.querySelectorAll<HTMLElement>(`div.mermaid[${DIAGRAM_SOURCE_ATTR}]`)];
  if (containers.length === 0) return;
  await loadLibrary("mermaid");
  // 待つ間に本文が描き直されて文書から外れた: 描いても表示されないため終える
  if (!root.isConnected) return;
  // mermaid を読み込めなかった: 各入れ物に通知と原文を入れる
  if (missingLibraries(["mermaid"]).length > 0) {
    for (const container of containers) {
      container.replaceChildren(
        libraryNotice({ names: ["mermaid"], what: "図" }),
        h({
          tag: "pre",
          attrs: { class: "dg-raw" },
          children: [container.getAttribute(DIAGRAM_SOURCE_ATTR) ?? ""],
        }),
      );
    }
    return;
  }
  initializeMermaid();
  // この呼び出しで描いた・コピーした図だけを、次の呼び出しのために覚える
  const drawn = new Map<string, { svg: string; id: string }>();
  for (const container of containers) {
    const source = container.getAttribute(DIAGRAM_SOURCE_ATTR) ?? "";
    const id = nextDiagramId();
    try {
      // 直前に描いた同じ記法の図: 描き直さず、新規の ID に置き換えてコピーする（同じ図が文書に 2 つあっても ID と参照が重ならない）
      const reused = lastDrawn.get(source);
      const svg =
        reused === undefined
          ? (await mermaidOf().render(id, source)).svg
          : reused.svg.replace(new RegExp(`${reused.id}(?![0-9])`, "g"), id);
      container.innerHTML = svg;
      drawn.set(source, { svg, id });
    } catch {
      // 描けなかった図: mermaid が body に残した作業用の要素を削除し、描けなかったことと原文を入れる
      document.getElementById(`d${id}`)?.remove();
      document.getElementById(id)?.remove();
      container.replaceChildren(
        h({ tag: "p", attrs: { class: "md-error" }, children: ["この図は表示できませんでした。原文を表示します。"] }),
        h({ tag: "pre", attrs: { class: "dg-raw" }, children: [source] }),
      );
    }
  }
  lastDrawn = drawn;
};
