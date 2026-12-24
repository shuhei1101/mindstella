// mdmark-ref.js の型（main.ts が読み込む）

/** mdmark のパッケージの情報を問い合わせる URL */
export declare const MDMARK_REGISTRY_URL: string;

/** 問い合わせられないときに使用する ref */
export declare const MDMARK_FALLBACK_REF: string;

/** 1 回の問い合わせ全体を待つミリ秒 */
export declare const MDMARK_REF_TIMEOUT_MS: number;

/** React の Storybook に ref を指定する meta 要素の名前 */
export declare const MDMARK_REF_META: string;

/** 問い合わせたバージョンを jsDelivr が配るかを確認する URL */
export declare const MDMARK_DIST_URL: string;

/** jsDelivr の確認全体を待つミリ秒 */
export declare const MDMARK_DIST_TIMEOUT_MS: number;

/** 画面が読み込む mdmark の ref を返却する */
export declare const resolveMdmarkRef: () => Promise<string>;
