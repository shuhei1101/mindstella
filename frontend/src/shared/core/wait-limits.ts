// 画面の待ちの上限。既定値を持ち、常駐サーバーから受けた値に置き換えて、使用する側へミリ秒で返却する

/** 待ちの上限の名前（『記録の取得』の `timeouts` のキー） */
export type WaitLimitName = "library_sec" | "file_check_sec" | "post_reveal_sec" | "recording_sec";

/** 名前ごとの既定の秒数。記録を受けるまでと、配る書き出しで使用する */
export const WAIT_LIMIT_DEFAULTS = {
  library_sec: 30,
  file_check_sec: 60,
  post_reveal_sec: 10,
  recording_sec: 10,
} as const satisfies Record<WaitLimitName, number>;

/** 名前ごとの、ホームの設定のキー（時間切れの記録の文に入れる） */
export const WAIT_LIMIT_KEYS = {
  library_sec: "preview.library.timeout_sec",
  file_check_sec: "preview.file_check.timeout_sec",
  post_reveal_sec: "preview.post_reveal.timeout_sec",
  recording_sec: "preview.recording.timeout_sec",
} as const satisfies Record<WaitLimitName, string>;

/** 今の秒数（描画の外で動くタイマーが参照するため、モジュールの変数に持つ） */
let limits: Record<WaitLimitName, number> = WAIT_LIMIT_DEFAULTS;

const listeners = new Set<() => void>();

const NAMES = Object.keys(WAIT_LIMIT_DEFAULTS) as WaitLimitName[];

/** 記録の `timeouts` を、画面で使用する値にする。値が変わった場合だけ、購読している処理へ知らせる */
export const setWaitLimits = (timeouts: Partial<Record<WaitLimitName, number>> | undefined): void => {
  const next = { ...WAIT_LIMIT_DEFAULTS, ...timeouts };
  if (NAMES.every((name) => next[name] === limits[name])) return;
  limits = next;
  for (const listener of listeners) listener();
};

/** 今の待ちの上限をミリ秒で返却する */
export const waitLimitMs = (name: WaitLimitName): number => limits[name] * 1000;

/** コンソールの記録に入れる、上限の秒数と設定のキーを返却する */
export const describeWaitLimit = (name: WaitLimitName): string => `${String(limits[name])} 秒（設定のキー: ${WAIT_LIMIT_KEYS[name]}）`;

/** 待ちの上限が変わったときに呼ぶ関数を登録し、解除する関数を返却する */
export const onWaitLimitsChange = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};
