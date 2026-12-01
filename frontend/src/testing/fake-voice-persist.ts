// テスト用の残した録音: モジュール構成『voice-persist』を vi.mock で差し替えるときの録音とハンドル
import { vi } from "vitest";

import type { PersistedRecording, PersistHandle, PersistResult } from "@/shared/adapters/voice-persist";

/** D-1 のコメントの入力へ向けた、42 秒の残した録音（overrides で値を重ねる） */
export const persistedRecording = (overrides: Partial<PersistedRecording> = {}): PersistedRecording => ({
  id: "R-1",
  workspace: "W-1",
  key: "D-1#",
  destination: { target: "D-1", loc: null },
  view: "panel",
  label: "D-1 へのコメント",
  selection: { start: 0, end: 0 },
  mimeType: "audio/webm;codecs=opus",
  phase: "recording",
  elapsed: 42,
  bytes: 6,
  chunks: 2,
  startedAt: 1,
  ...overrides,
});

/** append・update が results を順に返却し（尽きたら saved）、呼ばれた回数を数える書き込みのハンドル */
export const fakePersistHandle = (results: readonly PersistResult[] = []): PersistHandle & { append: ReturnType<typeof vi.fn>; update: ReturnType<typeof vi.fn>; remove: ReturnType<typeof vi.fn> } => {
  let index = 0;
  const next = (): Promise<PersistResult> => {
    const result = results[index] ?? "saved";
    index += 1;
    return Promise.resolve(result);
  };
  return { id: "R-1", append: vi.fn(next), update: vi.fn(() => Promise.resolve<PersistResult>("saved")), remove: vi.fn(() => Promise.resolve()) };
};
