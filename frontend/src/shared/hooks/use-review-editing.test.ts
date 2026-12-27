import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { ReviewItem } from "@/shared/core/comments";
import { useReviewEditing } from "@/shared/hooks/use-review-editing";
import { openVoice, resetVoiceStore, restoreVoice, startVoice, type VoiceView } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { fakePersistHandle, persistedRecording } from "@/testing/fake-voice-persist";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";

// 録音を端末に残すモジュール
const persist = vi.hoisted(() => ({ beginPersist: vi.fn(), listPersisted: vi.fn(), loadPersistedAudio: vi.fn(), removePersisted: vi.fn() }));
vi.mock("@/shared/adapters/voice-persist", async (original) => ({ ...(await original<object>()), ...persist }));

/** D-1 へのレビュー中の書き込みを作る */
const item = ({ id, body }: { id: string; body: string }): ReviewItem => ({ id, thread: null, target: "D-1", loc: null, body, created: "2026-11-01T00:01:00+00:00" });

const ITEMS = [item({ id: "C-1", body: "確認: " }), item({ id: "C-2", body: "了解" })];

/** C-1 の修正の入力を、入力していた文字「確認: 至急、」で録音する */
const recordC1 = (view: VoiceView) =>
  startVoice({ key: "review:C-1", destination: { review: "C-1", thread: null, target: "D-1" }, view, label: "D-1 へのコメントの修正", body: "確認: 至急、", selection: { start: 4, end: 4 } });

beforeEach(() => {
  persist.beginPersist.mockReset().mockImplementation(() => Promise.resolve(fakePersistHandle()));
  persist.listPersisted.mockReset().mockResolvedValue([]);
  persist.removePersisted.mockReset().mockResolvedValue(undefined);
  installFakeMedia();
  installFakeWakeLock();
});

afterEach(() => {
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
});

describe("useReviewEditing", () => {
  // 開いて書き換え、閉じると保存済みの本文に戻る（正常系）
  test("use_review_editing", () => {
    // 準備
    const { result } = renderHook(() => useReviewEditing({ view: "review", items: ITEMS }));
    act(() => { result.current.startEditing("C-2"); });
    // 実行・検証
    act(() => { result.current.changeBody("了解しました"); });
    expect(result.current.editing).toEqual({ id: "C-2", body: "了解しました", error: null });
    act(() => { result.current.failEditing({ id: "C-2", body: "了解しました", error: "本文が長すぎます" }); });
    expect(result.current.editing).toEqual({ id: "C-2", body: "了解しました", error: "本文が長すぎます" });
    act(() => { result.current.stopEditing(); });
    expect(result.current.editing).toBeNull();
    act(() => { result.current.startEditing("C-2"); });
    expect(result.current.editing).toEqual({ id: "C-2", body: "了解", error: null });
  });

  // 録音していた書き込みへ切り替え、入力していた文字を残す（正常系）
  test("use_review_editing_when_voice_opened", async () => {
    // 準備
    await recordC1("review");
    const { result } = renderHook(() => useReviewEditing({ view: "review", items: ITEMS }));
    act(() => { result.current.startEditing("C-2"); });
    act(() => { result.current.changeBody("了解しました"); });
    // 実行
    act(() => { openVoice("review:C-1"); });
    // 検証
    expect(result.current.editing).toEqual({ id: "C-1", body: "確認: 至急、", error: null });
    // 実行・検証（残した文字は 1 回だけ入れる）
    act(() => { result.current.startEditing("C-2"); });
    expect(result.current.editing?.body).toBe("了解しました");
    act(() => { result.current.stopEditing(); });
    act(() => { result.current.startEditing("C-2"); });
    expect(result.current.editing?.body).toBe("了解");
  });

  // 開いている画面のまま、再読み込みの後に録音の行を開く（正常系）
  test.each([
    { view: "review" as const, recorded: "review" as const, expected: { id: "C-1", body: "確認: ", error: null } },
    { view: "panel" as const, recorded: "full" as const, expected: { id: "C-1", body: "確認: ", error: null } },
    { view: "thread" as const, recorded: "review" as const, expected: null },
  ])("use_review_editing_when_same_screen ($view, $recorded)", async ({ view, recorded, expected }) => {
    // 準備
    const { result } = renderHook(() => useReviewEditing({ view, items: ITEMS }));
    persist.listPersisted.mockResolvedValue([{ recording: persistedRecording({ key: "review:C-1", destination: { review: "C-1", thread: null, target: "D-1" }, view: recorded }), release: vi.fn() }]);
    await act(() => restoreVoice({ workspace: "W-1", exists: () => true }));
    // 実行
    act(() => { openVoice("review:C-1"); });
    // 検証
    expect(result.current.editing).toEqual(expected);
  });

  // 別の画面で書き換えていた文字も残す（正常系）
  test("use_review_editing_when_other_screen", async () => {
    // 準備
    await recordC1("review");
    const panel = renderHook(() => useReviewEditing({ view: "panel", items: ITEMS }));
    act(() => { panel.result.current.startEditing("C-2"); });
    act(() => { panel.result.current.changeBody("了解しました"); });
    // 実行
    act(() => { openVoice("review:C-1"); });
    const review = renderHook(() => useReviewEditing({ view: "review", items: ITEMS }));
    act(() => { review.result.current.startEditing("C-2"); });
    // 検証
    expect(panel.result.current.editing).toBeNull();
    expect(review.result.current.editing?.body).toBe("了解しました");
  });

  // 画面を開いたときに、録音の前に入力していた文字で開く（正常系）
  test.each([
    { view: "panel" as const, recorded: "panel" as const },
    { view: "panel" as const, recorded: "full" as const },
  ])("use_review_editing_when_mounted_while_recording ($view, $recorded)", async ({ view, recorded }) => {
    // 準備
    await recordC1(recorded);
    // 実行
    const { result } = renderHook(() => useReviewEditing({ view, items: ITEMS }));
    // 検証
    expect(result.current.editing).toEqual({ id: "C-1", body: "確認: 至急、", error: null });
  });
});
