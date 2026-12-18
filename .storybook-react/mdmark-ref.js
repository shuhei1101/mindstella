// Storybook（.storybook-react/）を起動するときに、画面が読み込む mdmark の ref を決める。
// npm registry に mdmark の dist-tags.develop が指す完全なバージョンを 1 回問い合わせ、jsDelivr がその配布物を配ることを確認する。
// 問い合わせられない・配らなければ develop にする。

// mdmark のパッケージの情報を問い合わせる URL
export const MDMARK_REGISTRY_URL = "https://registry.npmjs.org/@shuhei_nishikawa/mdmark";

// 問い合わせられないときに使用する ref（サーバーの mdmark_ref.py の MDMARK_DEVELOP_TAG と同じ）
export const MDMARK_FALLBACK_REF = "develop";

// 1 回の問い合わせ全体を待つミリ秒（サーバーの接続 1 秒と読み取り 1 秒の合計。fetch は接続と読み取りを分けて待てない）
export const MDMARK_REF_TIMEOUT_MS = 2000;

// React の Storybook に ref を指定する meta 要素の名前（.storybook-react/preview.tsx が参照する）
export const MDMARK_REF_META = "mindstella-mdmark-ref";

// 問い合わせたバージョンの dist/index.js を jsDelivr が配るかを確認する URL（{ref} にバージョン）
export const MDMARK_DIST_URL = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark@{ref}/dist/index.js";

// jsDelivr の確認全体を待つミリ秒（サーバーの jsDelivr の確認の接続 1 秒と読み取り 2 秒の合計）
export const MDMARK_DIST_TIMEOUT_MS = 3000;

// jsDelivr が配布物を配っていることを示すステータス
const SERVED_STATUSES = [200, 206];

// 完全なバージョンの構造（サーバーの mdmark_ref.py の NPM_VERSION と同じ）
const NPM_VERSION = /^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$/;

/** dist-tags.develop が指す完全なバージョンを問い合わせ、jsDelivr が配れば返却する。問い合わせられない・配らなければ理由を 1 行出し、develop を返却する */
export async function resolveMdmarkRef() {
  try {
    const response = await fetch(MDMARK_REGISTRY_URL, {
      headers: { Accept: "application/vnd.npm.install-v1+json", "User-Agent": "mindstella" },
      signal: AbortSignal.timeout(MDMARK_REF_TIMEOUT_MS),
    });
    const body = response.ok ? await response.json() : undefined;
    const version = body?.["dist-tags"]?.develop;
    if (typeof version !== "string" || !NPM_VERSION.test(version)) {
      console.warn(`mdmark の develop のバージョンを問い合わせられないため ${MDMARK_FALLBACK_REF} を使います: HTTP ${response.status}`);
      return MDMARK_FALLBACK_REF;
    }
    // jsDelivr が配る: そのバージョンを読み込む（本文は読まずに捨てる）
    const dist = await fetch(MDMARK_DIST_URL.replace("{ref}", version), {
      headers: { Range: "bytes=0-0", "User-Agent": "mindstella" },
      signal: AbortSignal.timeout(MDMARK_DIST_TIMEOUT_MS),
    });
    await dist.body?.cancel();
    if (SERVED_STATUSES.includes(dist.status)) return version;
    console.warn(`jsDelivr が mdmark の ${version} を配らないため ${MDMARK_FALLBACK_REF} を使います: HTTP ${dist.status}`);
  } catch (error) {
    console.warn(`mdmark の develop のバージョンを問い合わせられないため ${MDMARK_FALLBACK_REF} を使います: ${String(error)}`);
  }
  return MDMARK_FALLBACK_REF;
}
