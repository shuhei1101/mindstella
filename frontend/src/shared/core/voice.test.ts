import { afterEach, describe, expect, test, vi } from "vitest";

import {
  acquireWakeLock,
  drawWave,
  formatElapsed,
  insertAtCursor,
  micSupported,
  pushLevel,
  startRecording,
  VOICE_CHUNK_MS,
  voiceDestinationExists,
  WAVE_LEVELS_MAX,
  WAVE_SAMPLE_MS,
} from "@/shared/core/voice";
import { type CanvasCall, createRecordingContext } from "@/testing/fake-canvas";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";

afterEach(() => {
  removeFakeMedia();
  removeFakeWakeLock();
  vi.useRealTimers();
});

describe("micSupported", () => {
  // 両方があるときだけ真（正常系）
  test("mic_supported", () => {
    // 準備
    installFakeMedia();
    // 実行
    const supported = micSupported();
    removeFakeMedia();
    const unsupported = micSupported();
    // 検証
    expect([supported, unsupported]).toEqual([true, false]);
  });
});

describe("startRecording", () => {
  // 止めると音声を返却し、トラックを止める（正常系）
  test("start_recording", async () => {
    // 準備
    const media = installFakeMedia();
    // 実行
    const recording = await startRecording({ onLevel: () => {} });
    const blob = await recording.stop();
    // 検証
    expect(blob.type).toBe("audio/webm;codecs=opus");
    expect(media.stoppedTracks()).toBe(1);
  });

  // 許可の拒否とそれ以外（異常系）
  test("start_recording_when_rejected", async () => {
    // 準備
    installFakeMedia({ failure: "NotAllowedError" });
    const denied = startRecording({ onLevel: () => {} });
    // 実行・検証
    await expect(denied).rejects.toMatchObject({ name: "RecordingError", reason: "denied" });
    installFakeMedia({ failure: "NotFoundError" });
    await expect(startRecording({ onLevel: () => {} })).rejects.toMatchObject({ name: "RecordingError", reason: "no-microphone" });
  });
});

describe("startRecording の音量", () => {
  // 間隔ごとに音量を通知し、止めたら通知しない（正常系）
  test("start_recording_levels", async () => {
    // 準備
    vi.useFakeTimers();
    const media = installFakeMedia({ peaks: [192] });
    const levels: number[] = [];
    // 実行
    const recording = await startRecording({ onLevel: (level) => levels.push(level) });
    vi.advanceTimersByTime(WAVE_SAMPLE_MS * 2);
    await recording.stop();
    vi.advanceTimersByTime(WAVE_SAMPLE_MS);
    // 検証
    expect(levels).toEqual([0.5, 0.5]);
    expect(media.closedContexts()).toBe(1);
  });
});

describe("startRecording の一時停止", () => {
  // 一時停止の間は音量を知らせず、再開すると知らせる（正常系）
  test("start_recording_pause", async () => {
    // 準備
    vi.useFakeTimers();
    const media = installFakeMedia({ peaks: [192] });
    const levels: number[] = [];
    // 実行
    const recording = await startRecording({ onLevel: (level) => levels.push(level) });
    vi.advanceTimersByTime(WAVE_SAMPLE_MS);
    recording.pause();
    vi.advanceTimersByTime(WAVE_SAMPLE_MS * 2);
    const whilePaused = { closed: media.closedContexts(), stopped: media.stoppedTracks() };
    recording.resume();
    vi.advanceTimersByTime(WAVE_SAMPLE_MS);
    const blob = await recording.stop();
    // 検証
    expect([media.pausedRecorders(), media.resumedRecorders()]).toEqual([1, 1]);
    expect(levels).toHaveLength(2);
    expect(whilePaused).toEqual({ closed: 0, stopped: 0 });
    expect(blob).toBeInstanceOf(Blob);
  });
});

describe("startRecording の断片", () => {
  // 区切った断片を通知し、一時停止でもその時点までを通知する（正常系）
  test("start_recording_chunks", async () => {
    // 準備
    const media = installFakeMedia({ peaks: [192], stopChunk: null });
    const chunks: Blob[] = [];
    // 実行
    const recording = await startRecording(
      { onLevel: () => {}, onChunk: (chunk) => chunks.push(chunk) },
    );
    media.emitChunk(new Blob(["c1"]));
    media.emitChunk(new Blob(["c2"]));
    recording.pause();
    const blob = await recording.stop();
    // 検証
    expect(media.startedWith()).toBe(VOICE_CHUNK_MS);
    expect(chunks).toHaveLength(3);
    const [, , last] = chunks;
    expect(await blob.text()).toBe(`c1c2${(await last?.text()) ?? ""}`);
    expect(recording.mimeType).toBe("audio/webm;codecs=opus");
  });
});

describe("startRecording の途中の音声", () => {
  // 録音を止めずに、それまでの断片をつないで返却する（正常系）
  test("start_recording_collected", async () => {
    // 準備
    const media = installFakeMedia({ peaks: [192], stopChunk: null });
    const recording = await startRecording({ onLevel: () => {} });
    media.emitChunk(new Blob(["c1"]));
    media.emitChunk(new Blob(["c2"]));
    // 実行
    const blob = recording.collected();
    const stopsWhileCollected = media.stoppedRecorders();
    recording.cancel();
    // 検証
    expect(await blob.text()).toBe("c1c2");
    expect(blob.type).toBe("audio/webm;codecs=opus");
    expect(stopsWhileCollected).toBe(0);
    expect(media.stoppedTracks()).toBe(1);
  });
});

describe("pushLevel", () => {
  // 末尾に追加し、上限を超えた古いものを捨てる（正常系）
  test("push_level", () => {
    // 準備
    const full = Array.from({ length: WAVE_LEVELS_MAX }, (_, index) => index / 1000);
    const original = [0.1, 0.2];
    // 実行
    const pushedFull = pushLevel({ levels: full, level: 0.3 });
    // 検証
    expect(pushLevel({ levels: [], level: 0.5 })).toEqual([0.5]);
    expect(pushLevel({ levels: original, level: 1.4 })).toEqual([0.1, 0.2, 1]);
    expect(original).toEqual([0.1, 0.2]);
    expect(pushedFull).toHaveLength(WAVE_LEVELS_MAX);
    expect([pushedFull[0], pushedFull.at(-1)]).toEqual([0.001, 0.3]);
    expect(full).toHaveLength(WAVE_LEVELS_MAX);
  });
});

describe("insertAtCursor", () => {
  // カーソルの位置と選んだ範囲（正常系）
  test("insert_at_cursor", () => {
    // 実行・検証
    expect(insertAtCursor({ value: "確認: ", start: 4, end: 4, text: "案 A" })).toEqual({ value: "確認: 案 A", caret: 7 });
    expect(insertAtCursor({ value: "abc", start: 1, end: 2, text: "x" })).toEqual({ value: "axc", caret: 2 });
    expect(insertAtCursor({ value: "ab", start: 9, end: 9, text: "x" })).toEqual({ value: "abx", caret: 3 });
  });
});

describe("formatElapsed", () => {
  // 分と秒（正常系）
  test.each([
    [0, "0:00"],
    [72, "1:12"],
    [Number.NaN, "0:00"],
    [Number.POSITIVE_INFINITY, "0:00"],
  ])("format_elapsed(%s)", (seconds, expected) => {
    // 実行・検証
    expect(formatElapsed(seconds)).toBe(expected);
  });
});

describe("acquireWakeLock", () => {
  // 求めて解く（正常系）
  test("acquire_wake_lock", async () => {
    // 準備
    const wakeLock = installFakeWakeLock();
    // 実行
    const release = await acquireWakeLock();
    release();
    release();
    await Promise.resolve();
    // 検証
    expect(wakeLock.requested()).toEqual(["screen"]);
    expect(wakeLock.released()).toBe(1);
  });

  // 持たない・断られたときは何もしない（異常系）
  test("acquire_wake_lock_when_unavailable", async () => {
    for (const mode of ["missing", "denied"] as const) {
      // 準備
      const wakeLock = installFakeWakeLock(mode);
      // 実行
      const release = await acquireWakeLock();
      // 検証
      expect(() => { release(); }).not.toThrow();
      expect(wakeLock.released()).toBe(0);
    }
  });
});

describe("voiceDestinationExists", () => {
  // 行き先の有無（正常系）
  test("voice_destination_exists", () => {
    // 準備
    const ids = { itemIds: new Set(["T-1"]), threadIds: new Set(["TH-1"]) };
    const exists = voiceDestinationExists({ ...ids, claudeMdTargets: new Set(["local-rule", "claude-md:/a/CLAUDE.md"]) });
    const other = { target: "claude-md:/b/CLAUDE.md", loc: null };
    // 実行
    const results = [
      { target: "T-1", loc: null },
      { target: "T-9", loc: null },
      { target: null, loc: null },
      { thread: "TH-1" },
      { thread: "TH-9" },
      { target: "local-rule", loc: null },
      { target: "claude-md:/a/CLAUDE.md", loc: null },
      other,
    ].map((destination) => exists(destination));
    // 検証
    expect(results).toEqual([true, false, true, true, false, true, true, false]);
    expect(voiceDestinationExists({ ...ids, claudeMdTargets: null })(other)).toBe(true);
  });
});

/** 記録のうち、描く順番を確かめる呼び出しだけを名前と引数で返す */
const drawCalls = (calls: CanvasCall[]): CanvasCall[] => calls.filter((call) => ["setTransform", "clearRect", "beginPath", "roundRect", "set:fillStyle", "fill"].includes(call.name));

describe("drawWave", () => {
  // 右端を最新の音量にして描く（正常系）
  test("draw_wave", () => {
    // 準備
    const { context, calls } = createRecordingContext();
    // 実行
    drawWave({ context, levels: [0.5, 1], size: { width: 20, height: 10, scale: 2 }, color: "red" });
    // 検証
    expect(drawCalls(calls)).toEqual([
      { name: "setTransform", args: [2, 0, 0, 2, 0, 0] },
      { name: "clearRect", args: [0, 0, 20, 10] },
      { name: "beginPath", args: [] },
      { name: "roundRect", args: [17, 0, 3, 10, 1] },
      { name: "roundRect", args: [12, 2.5, 3, 5, 1] },
      { name: "set:fillStyle", args: ["red"] },
      { name: "fill", args: [] },
    ]);
  });

  // 幅からはみ出した前の音量は描かない（正常系）
  test("draw_wave_when_overflow", () => {
    // 準備
    const { context, calls } = createRecordingContext();
    // 実行
    drawWave({ context, levels: Array.from({ length: 10 }, () => 0.5), size: { width: 12, height: 10, scale: 1 }, color: "red" });
    // 検証
    expect(calls.filter((call) => call.name === "roundRect").map((call) => call.args[0])).toEqual([9, 4, -1]);
  });

  // 無音でも最小の高さで描く（正常系）
  test("draw_wave_when_silent", () => {
    // 準備
    const { context, calls } = createRecordingContext();
    // 実行
    drawWave({ context, levels: [0], size: { width: 10, height: 10, scale: 1 }, color: "red" });
    // 検証
    expect(calls.filter((call) => call.name === "roundRect").map((call) => call.args)).toEqual([[7, 4, 3, 2, 1]]);
  });
});
