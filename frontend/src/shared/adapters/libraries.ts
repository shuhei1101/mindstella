// 描画のライブラリ（mdmark・mermaid・marked・jsdiff）を読み込む。mdmark は『記録の取得』の `mdmark_ref` から `integrity` なしで、それ以外はプラグインの libraries.json の URL から `integrity` で確認して読み込む。配る書き出しは HTML が中に持つ配布ファイルを読み込む
import { useSyncExternalStore } from "react";

import libraryRows from "../../../../plugins/mindstella/skills/mindmap/preview/libraries.json";
import { describeWaitLimit, onWaitLimitsChange, waitLimitMs } from "@/shared/core/wait-limits";

/** jsDelivr の npm の mdmark の `dist/` の URL の形式（`{ref}` に『記録の取得』の `mdmark_ref`。受ける前は `develop`） */
export const MDMARK_CDN_BASE = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark@{ref}/dist";

/** ref を受ける前（前のバージョンの配信が `mdmark_ref` を返却しないときも）に読み込む mdmark の dist-tag */
const MDMARK_FALLBACK_REF = "develop";

/** mdmark の `mount` の `config.map`（mdmark の設定の `map` と同じ構造） */
type MdmarkMapConfig = Record<string, unknown>;

/** 『記録の取得』の `settings.mdmark` */
export type MdmarkSettings = { version?: string; map?: MdmarkMapConfig; media?: { "max-height"?: string } };

/** 設定が動画と画像の高さの上限を持たないときに指定する、画面の高さに対する上限 */
const MEDIA_MAX_HEIGHT_DEFAULT = "40%";

let mdmarkRef = MDMARK_FALLBACK_REF;
let mdmarkMap: MdmarkMapConfig | undefined;
let mediaMaxHeight = MEDIA_MAX_HEIGHT_DEFAULT;

/** 『記録の取得』の `settings.mdmark` と `mdmark_ref` を受け取り、mdmark を読み込む URL（`mdmark_ref`。無ければ `develop`）と `mount` に指定する `map`・`media` を決める。読み込み始めた後に違う ref を受けたら、次に開いた画面から使用する */
export const setMdmarkSettings = ({ settings, ref }: { settings: MdmarkSettings | undefined; ref: string | undefined }): void => {
  mdmarkRef = ref ?? MDMARK_FALLBACK_REF;
  mdmarkMap = settings?.map;
  mediaMaxHeight = settings?.media?.["max-height"] ?? MEDIA_MAX_HEIGHT_DEFAULT;
};

/** `setMdmarkSettings` で決めた mdmark の JavaScript と CSS の URL を返却する（ref を受けていなければ `develop`） */
export const mdmarkUrls = (): { js: string; css: string } => {
  const base = MDMARK_CDN_BASE.replace("{ref}", mdmarkRef);
  return { js: `${base}/index.js`, css: `${base}/index.css` };
};

/** `setMdmarkSettings` で受けた `map`（`mount` の `config.map` に引き渡す）を返却する */
export const mdmarkMapConfig = (): MdmarkMapConfig | undefined => mdmarkMap;

/** `mount` の `config.media` に指定する、動画と画像の高さの上限（設定に無ければ既定）を返却する */
export const mdmarkMediaConfig = (): { "max-height": string } => ({ "max-height": mediaMaxHeight });

/** URL の ES モジュールを読み込む関数（単体テストで差し替える） */
type ImportModule = (url: string) => Promise<unknown>;

const importByUrl: ImportModule = (url) => import(/* @vite-ignore */ url) as Promise<unknown>;
let importModule: ImportModule = importByUrl;

/** script 要素で読み込むライブラリの名前 */
type ScriptLibraryName = "marked" | "mermaid" | "jsdiff";

/** libraries.json の package と、画面が引くライブラリの名前の対応 */
const PACKAGE_NAMES = { marked: "marked", mermaid: "mermaid", diff: "jsdiff" } as const satisfies Record<string, ScriptLibraryName>;

/** libraries.json の 1 行（global を持つ行は script 要素で読み込むライブラリ、files を持つ行は mdmark が読み込む色分けのライブラリ） */
type LibraryRow = { package: string; url: string; integrity?: string; global?: string; files?: Record<string, string> };

/** script 要素で読み込むライブラリの行 */
type ScriptLibraryRow = LibraryRow & { integrity: string; global: string };

/** script 要素で読み込むライブラリの URL・integrity と、読み込めたときに配置されるグローバルの名前（プラグインの libraries.json の global を持つ行を名前で引ける構造にしたもの） */
export const LIBRARIES = Object.fromEntries(
  (libraryRows as LibraryRow[]).filter((row): row is ScriptLibraryRow => row.global !== undefined && row.integrity !== undefined).map((row) => [PACKAGE_NAMES[row.package as keyof typeof PACKAGE_NAMES], { url: row.url, integrity: row.integrity, global: row.global }]),
) as Record<ScriptLibraryName, { url: string; integrity: string; global: string }>;

/** ライブラリの名前 */
export type LibraryName = ScriptLibraryName | "mdmark";

/** 読み込みの状態 */
type LibraryStatus = "loading" | "ready" | "failed";

/** hook が返却する状態 */
export type LibraryState = { status: LibraryStatus; library: unknown };

const loading = new Map<LibraryName, Promise<unknown>>();
/** 読み込みを始めた時刻（`performance.now()` の値） */
const startedAt = new Map<LibraryName, number>();
const loaded = new Map<LibraryName, unknown>();
const failed = new Set<LibraryName>();
const listeners = new Set<() => void>();

const notify = (): void => {
  for (const listener of listeners) listener();
};

/** script 要素で読み込み、配置されたグローバルを返却する。グローバルが既にあれば（配る書き出しの中身を持つ script 要素が配置したもの）それを返却する */
const loadScript = (name: ScriptLibraryName): Promise<unknown> =>
  new Promise((resolve, reject) => {
    const { url, integrity, global } = LIBRARIES[name];
    const present: unknown = Reflect.get(window, global);
    if (present !== undefined) {
      resolve(present);
      return;
    }
    const script = document.createElement("script");
    script.src = url;
    script.integrity = integrity;
    script.crossOrigin = "anonymous";
    script.addEventListener("load", () => {
      resolve(Reflect.get(window, global));
    });
    script.addEventListener("error", () => {
      reject(new Error(url));
    });
    document.head.appendChild(script);
  });

/** 配る書き出しが mdmark の本体と部品の中身を持つ要素の ID の頭（部品は `-{部品の名前}` を付ける） */
const MDMARK_EMBEDDED_ID = "mindmap-mdmark";

/** 配る書き出しで mount の config.syntax.url に指定する相対の URL（HTML の import map がこの下の本体と言語定義を data: の URL に割り当てる） */
export const SYNTAX_EXPORT_URL = "./highlightjs/";

/** libraries.json の色分けのライブラリのパッケージ */
const SYNTAX_PACKAGE = "@highlightjs/cdn-assets";

/** mount の config.syntax.url に指定する色分けのライブラリのフォルダの URL（配る書き出しは SYNTAX_EXPORT_URL、サーバーの配信は libraries.json の行の url） */
export const syntaxUrl = (): string => {
  if (document.getElementById(MDMARK_EMBEDDED_ID) !== null) return SYNTAX_EXPORT_URL;
  const row = (libraryRows as LibraryRow[]).find((candidate) => candidate.package === SYNTAX_PACKAGE);
  if (row === undefined) throw new Error(`libraries.json に ${SYNTAX_PACKAGE} の行がありません`);
  return row.url;
};

/** mdmark の部品の名前 */
const MDMARK_PART_NAMES = ["map", "view", "comments"] as const;

/** 中身の文字を Blob の URL にして import() する */
const importText = async (text: string): Promise<unknown> => {
  const url = URL.createObjectURL(new Blob([text], { type: "text/javascript" }));
  try {
    return await importModule(url);
  } finally {
    URL.revokeObjectURL(url);
  }
};

/** 配る書き出しの、中身を持つ mdmark を読み込み、部品の読み込みを中身へ差し替える */
const loadEmbeddedMdmark = async (embedded: Element): Promise<unknown> => {
  const library = (await importText(embedded.textContent)) as { setPartModuleLoader?: (options: { name: string; loader: () => Promise<unknown> }) => void };
  for (const name of MDMARK_PART_NAMES) {
    const part = document.getElementById(`${MDMARK_EMBEDDED_ID}-${name}`);
    if (part === null || library.setPartModuleLoader === undefined) continue;
    const text = part.textContent;
    library.setPartModuleLoader({ name, loader: () => importText(text) });
  }
  return library;
};

/** 設定のバージョンの mdmark の CSS を link で読み込み、JavaScript を `integrity` なしで読み込む。配る書き出しは中身を持つ mdmark を読み込む */
const loadMdmark = async (): Promise<unknown> => {
  const embedded = document.getElementById(MDMARK_EMBEDDED_ID);
  if (embedded !== null) return await loadEmbeddedMdmark(embedded);
  const { js, css } = mdmarkUrls();
  if (document.querySelector(`link[href="${css}"]`) === null) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = css;
    link.crossOrigin = "anonymous";
    document.head.appendChild(link);
  }
  return await importModule(js);
};

/** 始めてから上限を過ぎたら拒否する。待つ間に上限が変わったら、始めた時刻から残り時間を計算し直す。上限の後に届いた結果は捨てる */
const withTimeout = async ({ name, promise }: { name: LibraryName; promise: Promise<unknown> }): Promise<unknown> => {
  const started = performance.now();
  let timer: number | undefined;
  let stop: (() => void) | undefined;
  const timeout = new Promise<never>((_, reject) => {
    const arm = (): void => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        const message = `${name} の読み込みが終わりません。時間切れ: ${describeWaitLimit("library_sec")}`;
        console.warn(message);
        reject(new Error(message));
      }, Math.max(started + waitLimitMs("library_sec") - performance.now(), 0));
    };
    stop = onWaitLimitsChange(arm);
    arm();
  });
  try {
    return await Promise.race([promise, timeout]);
  } finally {
    window.clearTimeout(timer);
    stop?.();
  }
};

/** ライブラリの読み込みを始める。配る書き出しは通信を待たないため、上限を適用しない */
const startLoading = (name: LibraryName): Promise<unknown> => {
  const promise = name === "mdmark" ? loadMdmark() : loadScript(name);
  return document.getElementById(MDMARK_EMBEDDED_ID) === null ? withTimeout({ name, promise }) : promise;
};

/** 1 つのライブラリを 1 度だけ読み込み、結果を返却する。読み込めないか上限を過ぎたら、代わりを読み込まず null を返却する */
export const loadLibrary = (name: LibraryName): Promise<unknown> => {
  const started = loading.get(name);
  if (started !== undefined) return started;
  startedAt.set(name, performance.now());
  const promise = startLoading(name)
    .then((library) => {
      if (library === undefined) throw new Error(name);
      loaded.set(name, library);
      notify();
      return library;
    })
    .catch(() => {
      failed.add(name);
      notify();
      return null;
    });
  loading.set(name, promise);
  return promise;
};

/** 読み込めたライブラリを返却する。読み込めていなければ null */
export const getLibrary = (name: LibraryName): unknown => loaded.get(name) ?? null;

/** 読み込みの状態を返却する */
export const libraryState = (name: LibraryName): LibraryStatus => {
  if (loaded.has(name)) return "ready";
  return failed.has(name) ? "failed" : "loading";
};

const subscribe = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** ライブラリを読み込み始め、読み込みの状態を返却する */
export const useLibrary = (name: LibraryName): LibraryState => {
  void loadLibrary(name);
  const status = useSyncExternalStore(subscribe, () => libraryState(name));
  // React Compiler が取得を覚えないよう、状態で分ける
  return { status, library: status === "ready" ? getLibrary(name) : null };
};

/** 指定したライブラリのうち、読み込みの途中のものを最も早く始めた時刻を返却する。途中のものが無ければ null */
const waitingSince = (names: LibraryName[]): number | null => {
  const starts = names.flatMap((name) => (libraryState(name) === "loading" ? (startedAt.get(name) ?? []) : []));
  return starts.length === 0 ? null : Math.min(...starts);
};

/** 指定したライブラリを読み込み始め、待っている間は最も早く読み込みを始めた時刻を、待つものが無ければ null を返却する */
export const useLibraryWait = (names: LibraryName[]): number | null => {
  for (const name of names) void loadLibrary(name);
  return useSyncExternalStore(subscribe, () => waitingSince(names));
};

/** テストの間で読み込みの状態と mdmark の設定を削除する */
export const resetLibrariesForTest = (): void => {
  loading.clear();
  startedAt.clear();
  loaded.clear();
  failed.clear();
  setMdmarkSettings({ settings: undefined, ref: undefined });
  importModule = importByUrl;
};

/** テストで mdmark の `import()` を差し替える */
export const setMdmarkImportForTest = (fake: ImportModule): void => {
  importModule = fake;
};
