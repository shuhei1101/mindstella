/**
 * 単体テストで条件を満たすまで待つ時間の上限（ミリ秒）。Testing Library の待ちと `vi.waitFor` の両方で使用する。
 * 負荷が高い間（1 コアあたりの負荷 10）に実測した最も長い待ち 4.7 秒の 10 倍を切り上げた値で、`vitest.config.ts` の `testTimeout` より短くする
 */
export const WAIT_TIMEOUT_MS = 50_000;
