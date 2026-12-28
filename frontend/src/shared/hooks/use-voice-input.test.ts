import { useQuery } from "@tanstack/react-query";
import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { VOICE_TEXT, WAVE_SAMPLE_MS } from "@/shared/core/voice";
import { commentsQuery } from "@/shared/hooks/preview-queries";
import { useTranscriptionStatus, useVoiceInput } from "@/shared/hooks/use-voice-input";
import { finishVoice, resetVoiceStore, restoreVoice, startVoice } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { persistedRecording } from "@/testing/fake-voice-persist";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { RECORDS } from "@/testing/msw/handlers";
import { stubRecords } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";
import { waitLimitMs } from "@/shared/core/wait-limits";

// 録音を端末に残すモジュール
const persist = vi.hoisted(() => ({ beginPersist: vi.fn(() => Promise.resolve(null)), listPersisted: vi.fn(), loadPersistedAudio: vi.fn(), removePersisted: vi.fn(() => Promise.resolve()) }));
vi.mock("@/shared/adapters/voice-persist", async (original) => ({ ...(await original<object>()), ...persist }));

const AVAILABLE = { available: true, reason: null, detail: null, presets: [], preset: null };

afterEach(() => {
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
  vi.useRealTimers();
});

/** D-1 のコメントの入力の音声入力の hook を、中身の書き換えを記録して描く */
const renderVoice = async ({ body, key = "D-1#" }: { body: string; key?: string }) => {
  const onBodyChange = vi.fn();
  const onAdded = vi.fn();
  const rendered = await renderPreviewHook({ path: "/", useHook: () => {
    // レビュー中の書き込みを出す画面と同じく、query を購読する
    useQuery(commentsQuery());
    return useVoiceInput({
      key,
      destination: { target: "D-1", loc: null },
      view: "panel",
      label: "D-1 へのコメント",
      body,
      onBodyChange,
      getSelection: () => ({ start: body.length, end: body.length }),
      onAdded,
    });
  } },
  );
  return { ...rendered, onBodyChange, onAdded };
};

/** 文字起こしと、レビュー中への追加・修正の応答を差し替え、追加・修正の本文を記録する */
const stubDelivery = (editStatus = 200) => {
  const added: unknown[] = [];
  const edited: unknown[] = [];
  server.use(
    http.get("/api/transcription", () => HttpResponse.json(AVAILABLE)),
    http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
    http.post("/api/comments", async ({ request }) => {
      added.push(await request.json());
      return HttpResponse.json({ id: "C-2", created: "2026-11-14T00:00:00+00:00", count: 3 }, { status: 201 });
    }),
    http.patch("/api/comments/:id", async ({ request }) => {
      const body = (await request.json()) as { body: string };
      edited.push(body);
      if (editStatus !== 200) return HttpResponse.json({ type: "about:blank", title: "Error", status: editStatus, detail: "本文が長すぎます" }, { status: editStatus });
      return HttpResponse.json({ id: "C-1", body: body.body, loc: null });
    }),
  );
  return { added, edited };
};

describe("useTranscriptionStatus", () => {
  // 可否を読み込む（正常系）
  test("use_transcription_status", async () => {
    // 準備
    server.use(http.get("/api/transcription", () => HttpResponse.json({ ...AVAILABLE, available: false, reason: "stopped", detail: "x" })));
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: useTranscriptionStatus });
    // 検証
    await waitFor(() => { expect(result.current.data?.reason).toBe("stopped"); });
  });
});

describe("useVoiceInput", () => {
  // 録音して押した終え方で分ける（正常系）
  test.each([
    { finish: "insert" as const, changed: [["確認: 案 A にする"]], status: "inserted", added: [], calls: [] },
    { finish: "submit" as const, changed: [], status: "idle", added: [{ target: "D-1", loc: null, body: "確認: 案 A にする" }], calls: [[{ count: 3, away: false }]] },
  ])("use_voice_input ($finish)", async ({ finish, changed, status, added, calls }) => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const api = stubDelivery();
    let respond: (() => void) | undefined;
    let reads = 0;
    const readsWhenAdded: number[] = [];
    server.use(
      http.get("/api/comments", () => {
        reads += 1;
        return HttpResponse.json({ items: [], drafts: [] });
      }),
      http.post(
        "/api/transcriptions",
        () =>
          new Promise<Response>((resolve) => {
            respond = () => { resolve(HttpResponse.json({ text: "案 A にする" })); };
          }),
      ),
    );
    const { result, onBodyChange, onAdded } = await renderVoice({ body: "確認: " });
    onAdded.mockImplementation(() => { readsWhenAdded.push(reads); });
    await act(() => result.current.onVoiceStart());
    // 実行
    act(() => void result.current.onVoiceDone(finish));
    await waitFor(() => { expect(respond).toBeDefined(); });
    const during = [result.current.voice, result.current.finishing];
    act(() => respond?.());
    // 検証
    await waitFor(() => { expect(result.current.voice).toBe("idle"); });
    await waitFor(() => { expect(onAdded.mock.calls).toEqual(calls); });
    await waitFor(() => { expect(result.current.status).toBe(status); });
    expect(onBodyChange.mock.calls).toEqual(changed);
    // レビュー中の書き込みを再読み込みした後に知らせる
    expect(readsWhenAdded.every((count) => count >= 2)).toBe(true);
    expect(during).toEqual(["transcribing", finish]);
    expect(result.current.finishing).toBeUndefined();
    expect(api.added).toEqual(added);
  });

  // 記録に前の設定の値が残っていても、押した終え方で処理する（正常系）
  test("use_voice_input_when_action_remains", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const api = stubDelivery();
    stubRecords({ settings: { ...RECORDS.settings, transcription: { action: "send" } } });
    const { result, onBodyChange } = await renderVoice({ body: "確認: " });
    await act(() => result.current.onVoiceStart());
    // 実行
    await act(() => result.current.onVoiceDone("insert"));
    // 検証
    await waitFor(() => { expect(result.current.status).toBe("inserted"); });
    expect(onBodyChange).toHaveBeenCalledWith("確認: 案 A にする");
    expect(api.added).toEqual([]);
  });

  // 押せない理由と 503（異常系）
  test("use_voice_input_when_unavailable", async () => {
    // 準備
    server.use(
      http.get("/api/transcription", () => HttpResponse.json(AVAILABLE)),
      http.post("/api/transcriptions", () => HttpResponse.json({ type: "about:blank", title: "Service Unavailable", status: 503, detail: "対応していません", reason: "unsupported" }, { status: 503 })),
    );
    const noMicrophone = await renderVoice({ body: "" });
    // 実行・検証
    expect(noMicrophone.result.current.voice).toBe("disabled");
    expect(noMicrophone.result.current.voiceReason).toBe(VOICE_TEXT.noMicrophone);
    noMicrophone.unmount();
    installFakeMedia();
    installFakeWakeLock();
    const unsupported = await renderVoice({ body: "" });
    await act(() => unsupported.result.current.onVoiceStart());
    await act(() => unsupported.result.current.onVoiceDone("insert"));
    await waitFor(() => { expect(unsupported.result.current.voice).toBe("disabled"); });
    expect(unsupported.result.current.voiceReason).toBe("対応していません");
  });

  // 録音中の音量を levels に持ち、終えたら空にする（正常系）
  test("use_voice_input_levels", async () => {
    // 準備
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installFakeMedia({ peaks: [160, 224] });
    installFakeWakeLock();
    server.use(http.get("/api/transcription", () => HttpResponse.json(AVAILABLE)));
    const { result } = await renderVoice({ body: "" });
    // 実行
    await act(() => result.current.onVoiceStart());
    act(() => {
      vi.advanceTimersByTime(WAVE_SAMPLE_MS * 2);
    });
    const recorded = result.current.levels;
    act(() => { result.current.onVoiceCancel(); });
    // 検証
    expect(recorded).toEqual([0.25, 0.75]);
    expect(result.current.levels).toEqual([]);
  });

  // 部品が削除されても録音を続け、付き直したら結果を受け取る（正常系）
  test("use_voice_input_when_unmounted", async () => {
    // 準備
    const media = installFakeMedia();
    installFakeWakeLock();
    server.use(
      http.get("/api/transcription", () => HttpResponse.json(AVAILABLE)),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "x" })),
      http.post("/api/comments", () => HttpResponse.json({ id: "C-2", created: "2026-11-14T00:00:00+00:00", count: 3 }, { status: 201 })),
      http.put("/api/drafts", () => HttpResponse.json({ ok: true })),
    );
    const first = await renderVoice({ body: "" });
    await act(() => first.result.current.onVoiceStart());
    // 実行
    first.unmount();
    const stoppedWhileAway = media.stoppedTracks();
    await act(async () => {
      await finishVoice({ body: "", start: 0, end: 0, finish: "submit", mounted: () => false, refreshComments: () => Promise.resolve() });
    });
    const again = await renderVoice({ body: "" });
    // 検証
    expect(stoppedWhileAway).toBe(0);
    await waitFor(() => { expect(again.onAdded.mock.calls).toEqual([[{ count: 3, away: true }]]); });
    again.unmount();
    await startVoice({ key: "D-2#", destination: { target: "D-2", loc: null }, view: "panel", label: "D-2 へのコメント", body: "", selection: { start: 0, end: 0 } });
    const other = await renderVoice({ body: "" });
    expect(other.result.current.voice).toBe("disabled");
    expect(other.result.current.voiceReason).toBe(VOICE_TEXT.busy);
  });

  // 向けた先が変わった時に受け取った結果は、変わった後の入力欄へ適用する（正常系）
  test("use_voice_input_when_key_changed", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubDelivery();
    await startVoice({ key: "D-2#", destination: { target: "D-2", loc: null }, view: "panel", label: "D-2 へのコメント", body: "", selection: { start: 0, end: 0 } });
    const before = vi.fn();
    const after = vi.fn();
    const { result } = await renderPreviewHook({ path: "/", useHook: () => {
      const [input, setInput] = useState({ target: "D-1", onAdded: before });
      useVoiceInput({
        key: `${input.target}#`,
        destination: { target: input.target, loc: null },
        view: "panel",
        label: `${input.target} へのコメント`,
        body: "",
        onBodyChange: vi.fn(),
        getSelection: () => ({ start: 0, end: 0 }),
        onAdded: input.onAdded,
      });
      return { setInput };
    } });
    await act(async () => {
      await finishVoice({ body: "", start: 0, end: 0, finish: "submit", mounted: () => false, refreshComments: () => Promise.resolve() });
    });
    // 実行
    act(() => { result.current.setInput({ target: "D-2", onAdded: after }); });
    // 検証
    await waitFor(() => { expect(after.mock.calls).toEqual([[{ count: 3, away: true }]]); });
    expect(before).not.toHaveBeenCalled();
  });
});

describe("useVoiceInput の修正の入力", () => {
  // 修正の入力は押した終え方で書き込みを修正するか挿入だけにする（正常系）
  test.each([
    { name: "submit", finish: "submit" as const, editStatus: 200, edits: 1, editedCalls: 1, status: "idle", detail: null },
    { name: "insert", finish: "insert" as const, editStatus: 200, edits: 0, editedCalls: 0, status: "inserted", detail: null },
    { name: "submit_failed", finish: "submit" as const, editStatus: 422, edits: 1, editedCalls: 0, status: "voice-failed", detail: "本文が長すぎます" },
  ])("use_voice_input_when_review ($name)", async ({ finish, editStatus, edits, editedCalls, status, detail }) => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const api = stubDelivery(editStatus);
    const onBodyChange = vi.fn();
    const onEdited = vi.fn();
    const { result } = await renderPreviewHook({ path: "/", useHook: () =>
      useVoiceInput({
        key: "review:C-1",
        destination: { review: "C-1", thread: "TH-1", target: null },
        view: "thread",
        label: "TH-1 への返信の修正",
        body: "確認: ",
        onBodyChange,
        getSelection: () => ({ start: 4, end: 4 }),
        onEdited,
      }) },
    );
    // 実行
    await act(() => result.current.onVoiceStart());
    await act(() => result.current.onVoiceDone(finish));
    // 検証
    await waitFor(() => { expect(onBodyChange).toHaveBeenCalledWith("確認: 案 A にする"); });
    expect(api.edited).toEqual(Array.from({ length: edits }, () => ({ body: "確認: 案 A にする" })));
    expect(onEdited).toHaveBeenCalledTimes(editedCalls);
    expect([result.current.status, result.current.detail]).toEqual([status, detail]);
    expect(api.added).toEqual([]);
  });

  // 一時停止・再開して、一時停止中にも文字起こしできる（正常系）
  test("use_voice_input_pause", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    server.use(
      http.get("/api/transcription", () => HttpResponse.json(AVAILABLE)),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
    );
    const rendered = await renderVoice({ body: "確認: " });
    // 実行
    await act(() => rendered.result.current.onVoiceStart());
    act(() => { rendered.result.current.onVoicePause(); });
    const paused = rendered.result.current.voice;
    act(() => { rendered.result.current.onVoiceResume(); });
    const resumed = rendered.result.current.voice;
    act(() => { rendered.result.current.onVoicePause(); });
    await act(() => rendered.result.current.onVoiceDone("insert"));
    // 検証
    expect([paused, resumed]).toEqual(["paused", "recording"]);
    await waitFor(() => { expect(rendered.onBodyChange).toHaveBeenCalledWith("確認: 案 A にする"); });
    expect(rendered.result.current.status).toBe("inserted");
  });

  // 残っている録音の入力欄と、ほかの入力欄（正常系）
  test.each([
    ["D-1#", "restored"],
    ["D-2#", "disabled"],
  ] as const)("use_voice_input_when_restored (%s)", async (key, expected) => {
    // 準備
    installFakeMedia();
    server.use(http.get("/api/transcription", () => HttpResponse.json(AVAILABLE)));
    persist.listPersisted.mockResolvedValueOnce([{ recording: persistedRecording(), release: vi.fn() }]);
    await restoreVoice({ workspace: "W-1", exists: () => true });
    // 実行
    const { result } = await renderVoice({ body: "", key });
    // 検証
    await waitFor(() => { expect(result.current.voice).toBe(expected); });
    if (expected === "restored") expect(result.current.elapsed).toBe(42);
    else expect(result.current.voiceReason).toBe(VOICE_TEXT.restoredBusy);
  });

  // 失敗した後にやり直すと、前の失敗を先に取り除く（正常系）
  test("use_voice_input_when_retry_after_failed", async () => {
    // 準備
    installFakeMedia();
    stubDelivery();
    // 文字起こしを終えた後は、残っている録音が無い
    persist.listPersisted.mockResolvedValue([]);
    persist.listPersisted.mockResolvedValueOnce([{ recording: persistedRecording(), release: vi.fn() }]);
    persist.loadPersistedAudio.mockResolvedValue(new Blob(["abc"], { type: "audio/webm;codecs=opus" }));
    await restoreVoice({ workspace: "W-1", exists: () => true });
    let respond: (() => void) | undefined;
    server.use(
      http.post("/api/transcriptions", () => HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "x" }, { status: 502 }), { once: true }),
      http.post(
        "/api/transcriptions",
        () =>
          new Promise<Response>((resolve) => {
            respond = () => { resolve(HttpResponse.json({ text: "x" })); };
          }),
      ),
    );
    const { result } = await renderVoice({ body: "" });
    // 実行
    await act(() => result.current.onVoiceDone("submit"));
    const failed = result.current.status;
    act(() => void result.current.onVoiceDone("submit"));
    await waitFor(() => { expect(respond).toBeDefined(); });
    const retrying = result.current.status;
    await act(async () => { respond?.(); await Promise.resolve(); });
    // 検証
    expect([failed, retrying]).toEqual(["voice-failed", "idle"]);
  });

  // 途切れた録音の入力欄は残っている録音と同じく出し、ほかの入力欄は押せない（正常系）
  test.each([
    ["D-1#", "restored"],
    ["D-2#", "disabled"],
  ] as const)("use_voice_input_when_stalled (%s)", async (key, expected) => {
    // 準備: D-1 の録音を途切れさせる
    vi.useFakeTimers();
    installFakeMedia();
    installFakeWakeLock();
    await startVoice({ key: "D-1#", destination: { target: "D-1", loc: null }, view: "panel", label: "D-1 へのコメント", body: "", selection: { start: 4, end: 4 } });
    await vi.advanceTimersByTimeAsync(waitLimitMs("recording_sec"));
    vi.useRealTimers();
    const transcribed: unknown[] = [];
    server.use(
      http.get("/api/transcription", () => HttpResponse.json(AVAILABLE)),
      http.post("/api/transcriptions", () => {
        transcribed.push(true);
        return HttpResponse.json({ text: "案 A にする" });
      }),
    );
    // 実行
    const rendered = await renderVoice({ body: "確認: ", key });
    // 検証
    await waitFor(() => { expect(rendered.result.current.voice).toBe(expected); });
    if (expected === "disabled") {
      expect(rendered.result.current.voiceReason).toBe(VOICE_TEXT.restoredBusy);
      return;
    }
    // 実行
    await act(() => rendered.result.current.onVoiceDone("insert"));
    // 検証
    expect(transcribed).toHaveLength(1);
    await waitFor(() => { expect(rendered.result.current.status).toBe("inserted"); });
  });

  // 画面から消えた入力欄へ戻った後も、録音を始めた位置へ挿入する（正常系）
  test.each([
    { name: "recording", stalled: false, expected: "確認: 案 A にする至急" },
    { name: "stalled", stalled: true, expected: "確認: 至急案 A にする" },
  ])("use_voice_input_when_remounted_selection ($name)", async ({ stalled, expected }) => {
    // 準備
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installFakeMedia();
    installFakeWakeLock();
    stubDelivery();
    const onBodyChange = vi.fn();
    const renderAt = (position: number) =>
      renderPreviewHook({ path: "/", useHook: () =>
        useVoiceInput({ key: "review:C-1", destination: { review: "C-1", thread: null, target: "D-1" }, view: "panel", label: "D-1 へのコメントの修正", body: "確認: 至急", onBodyChange, getSelection: () => ({ start: position, end: position }) }) },
      );
    const first = await renderAt(4);
    await act(() => first.result.current.onVoiceStart());
    first.unmount();
    act(() => { vi.advanceTimersByTime(stalled ? waitLimitMs("recording_sec") : 0); });
    const second = await renderAt(6);
    // 実行
    await act(() => second.result.current.onVoiceDone("insert"));
    // 検証
    await waitFor(() => { expect(onBodyChange).toHaveBeenCalledWith(expected); });
  });
});
