import { renderHook } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { installReloadLog, RELOAD_LOG_KEY, type ReloadLogEntry } from "@/shared/adapters/reload-log";
import { formatElapsed, VOICE_TEXT } from "@/shared/core/voice";
import { workspaceKey } from "@/shared/core/workspace-path";
import {
  blockVoicePlayback,
  cancelVoice,
  discardReviewVoice,
  discardVoice,
  dismissVoiceNotice,
  dropReviewBody,
  finishVoice,
  isSameVoiceScreen,
  keepReviewBody,
  onVoiceOpen,
  openRestoredVoice,
  openVoice,
  pauseVoice,
  readVoiceState,
  resetVoiceStore,
  restoreVoice,
  resumeVoice,
  reviewBodyOf,
  startVoice,
  subscribeVoice,
  syncVoiceBody,
  takeVoiceResult,
  transcribeOrphanVoice,
  useVoiceMediaBlocked,
  voiceEditingOf,
  voiceInputOf,
  voiceLogContext,
} from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { fakePersistHandle, persistedRecording } from "@/testing/fake-voice-persist";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { server } from "@/testing/msw/server";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";
import { waitLimitMs } from "@/shared/core/wait-limits";

/** レビュー中の書き込みの再読み込み（すぐ終える） */
const refreshComments = (): Promise<void> => Promise.resolve();

/** D-1 のコメントの入力 */
const D1 = { key: "D-1#", destination: { target: "D-1", loc: null }, view: "panel" as const, label: "D-1 へのコメント", body: "確認: ", selection: { start: 4, end: 4 } };

/** D-2 のコメントの入力 */
const D2 = { key: "D-2#", destination: { target: "D-2", loc: null }, view: "panel" as const, label: "D-2 へのコメント", body: "", selection: { start: 0, end: 0 } };

/** C-1 への返信の修正の入力（スレッドの画面） */
const C1 = { key: "review:C-1", destination: { review: "C-1", thread: "TH-1", target: null }, view: "thread" as const, label: "TH-1 への返信の修正", body: "確認: 至急、", selection: { start: 4, end: 4 } };

// 録音を端末に残すモジュール（テストごとに既定の振る舞いへ戻す）
const persist = vi.hoisted(() => ({ beginPersist: vi.fn(), listPersisted: vi.fn(), loadPersistedAudio: vi.fn(), removePersisted: vi.fn() }));
vi.mock("@/shared/adapters/voice-persist", async (original) => ({ ...(await original<object>()), ...persist }));

beforeEach(() => {
  persist.beginPersist.mockReset().mockImplementation(() => Promise.resolve(fakePersistHandle()));
  persist.listPersisted.mockReset().mockResolvedValue([]);
  persist.loadPersistedAudio.mockReset().mockResolvedValue(new Blob(["abc"], { type: "audio/webm;codecs=opus" }));
  persist.removePersisted.mockReset().mockResolvedValue(undefined);
  resetVoiceStore();
});

afterEach(() => {
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
  vi.useRealTimers();
});

/** 文字起こしの応答を差し替え、レビュー中への追加・下書きの保存の本文を記録する */
const stubVoiceApi = (options: { transcribe?: () => Response | Promise<Response>; adds?: number; drafts?: number; edit?: number } = {}) => {
  const added: unknown[] = [];
  const drafts: unknown[] = [];
  const edited: { id: string; body: unknown }[] = [];
  server.use(
    http.patch("/api/comments/:id", async ({ params, request }) => {
      const body = await request.json();
      edited.push({ id: String(params["id"]), body });
      const status = options.edit ?? 200;
      if (status !== 200) return HttpResponse.json({ type: "about:blank", title: "Error", status, detail: "x" }, { status });
      return HttpResponse.json({ id: params["id"], body: (body as { body: string }).body, loc: null });
    }),
    http.post("/api/transcriptions", () => options.transcribe?.() ?? HttpResponse.json({ text: "案 A にする" })),
    http.post("/api/comments", async ({ request }) => {
      added.push(await request.json());
      const status = options.adds ?? 201;
      if (status !== 201) return HttpResponse.json({ type: "about:blank", title: "Error", status, detail: "x" }, { status });
      return HttpResponse.json({ id: "C-1", created: "2026-11-14T00:00:00+00:00", count: 3 }, { status: 201 });
    }),
    http.put("/api/drafts", async ({ request }) => {
      drafts.push(await request.json());
      const status = options.drafts ?? 200;
      if (status !== 200) return HttpResponse.json({ type: "about:blank", title: "Error", status, detail: "x" }, { status });
      return HttpResponse.json({ ok: true });
    }),
  );
  return { added, drafts, edited };
};

describe("startVoice", () => {
  // 1 つだけ録り、画面の消灯の抑止を求める（正常系）
  test("start_voice", async () => {
    // 準備
    installFakeMedia();
    const wakeLock = installFakeWakeLock();
    // 実行
    const first = await startVoice(D1);
    const second = await startVoice(D2);
    // 検証
    expect([first, second]).toEqual([null, null]);
    expect(readVoiceState().session?.key).toBe("D-1#");
    expect(readVoiceState().session?.phase).toBe("recording");
    expect(wakeLock.requested()).toEqual(["screen"]);
  });
});

describe("cancelVoice", () => {
  // 録音を捨てて抑止を解く（正常系）
  test("cancel_voice", async () => {
    // 準備
    const media = installFakeMedia();
    const wakeLock = installFakeWakeLock();
    await startVoice(D1);
    // 実行
    cancelVoice();
    await Promise.resolve();
    // 検証
    expect(media.stoppedTracks()).toBe(1);
    expect(wakeLock.released()).toBe(1);
    expect(readVoiceState().session).toBeNull();
  });
});

describe("finishVoice", () => {
  // 押した終え方で分ける（正常系）
  test.each([
    { finish: "insert" as const, expected: { kind: "inserted", body: "確認: 案 A にする", caret: 11 }, added: [], refreshes: 0 },
    { finish: "submit" as const, expected: { kind: "added", body: "", caret: null, count: 3 }, added: [{ target: "D-1", loc: null, body: "確認: 案 A にする" }], refreshes: 1 },
  ])("finish_voice ($finish)", async ({ finish, expected, added, refreshes }) => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const finishing: unknown[] = [];
    const refreshed: unknown[][] = [];
    const api = stubVoiceApi({
      transcribe: () => {
        finishing.push(readVoiceState().session?.finishing);
        return HttpResponse.json({ text: "案 A にする" });
      },
    });
    await startVoice(D1);
    // 実行
    const result = await finishVoice({ body: "確認: ", start: 4, end: 4, finish, mounted: () => true, refreshComments: () => { refreshed.push([...api.added]); return Promise.resolve(); } });
    // 検証
    expect(result).toMatchObject(expected);
    expect(finishing).toEqual([finish]);
    expect(api.added).toEqual(added);
    // 追加した後に 1 回だけ再読み込みする
    expect(refreshed).toEqual(Array.from({ length: refreshes }, () => added));
    expect(readVoiceState().session).toBeNull();
  });

  // 入力欄が画面に無い間に終わったら下書きへ適用し、失敗だけ通知する（正常系）
  test("finish_voice_when_unmounted", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    await startVoice(D1);
    // 実行
    await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => false, refreshComments });
    // 検証
    expect(readVoiceState().results["D-1#"]?.kind).toBe("added");
    expect(readVoiceState().notice).toBeNull();
    // 準備
    resetVoiceStore();
    const failing = stubVoiceApi({ adds: 500 });
    await startVoice(D1);
    // 実行
    await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => false, refreshComments });
    // 検証
    expect(failing.drafts).toEqual([{ target: "D-1", loc: null, body: "確認: 案 A にする" }]);
    expect(readVoiceState().notice).toEqual({ kind: "failed", text: VOICE_TEXT.awayAddFailed("D-1 へのコメント"), key: "D-1#" });
    // 準備
    resetVoiceStore();
    stubVoiceApi({ adds: 500, drafts: 500 });
    await startVoice(D1);
    // 実行
    await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => false, refreshComments });
    // 検証
    expect(readVoiceState().results["D-1#"]?.kind).toBe("failed");
    expect(readVoiceState().notice).toEqual({ kind: "failed", text: VOICE_TEXT.awayAddFailed("D-1 へのコメント"), key: "D-1#" });
  });

  // 文字起こし中に行き先が無くなって録音を捨てたら、レビュー中に追加せず・下書きも通知も適用しない（正常系）
  test("finish_voice_when_discarded", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    let respond: (() => void) | undefined;
    const api = stubVoiceApi({
      transcribe: () =>
        new Promise<Response>((resolve) => {
          respond = () => { resolve(HttpResponse.json({ text: "案 A にする" })); };
        }),
    });
    await startVoice(D1);
    const finishing = finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => false, refreshComments });
    await vi.waitFor(() => { expect(respond).toBeDefined(); }, WAIT_TIMEOUT_MS);
    // 実行
    discardVoice(() => false);
    respond?.();
    const result = await finishing;
    // 検証
    expect(result.kind).toBe("discarded");
    expect(api.added).toEqual([]);
    expect(api.drafts).toEqual([]);
    expect(readVoiceState().results).toEqual({});
    expect(readVoiceState().notice).toEqual({ kind: "discarded", text: VOICE_TEXT.discarded("D-1"), key: null });
  });

  // 文字起こしとレビュー中への追加の失敗（異常系）
  test.each([
    {
      name: "unavailable",
      api: { transcribe: () => HttpResponse.json({ type: "about:blank", title: "Service Unavailable", status: 503, detail: "止まっています", reason: "stopped" }, { status: 503 }) },
      expected: { kind: "unavailable", reason: "stopped" },
    },
    {
      name: "bad_gateway",
      api: { transcribe: () => HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "失敗の理由" }, { status: 502 }) },
      expected: { kind: "failed", body: "確認: " },
    },
    { name: "unreachable", api: { transcribe: () => HttpResponse.error() }, expected: { kind: "failed", body: "確認: ", detail: VOICE_TEXT.failed } },
    { name: "add_failed", api: { adds: 500 }, expected: { kind: "failed", body: "確認: 案 A にする", detail: VOICE_TEXT.addFailed } },
  ])("finish_voice_when_failed ($name)", async ({ api, expected }) => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi(api);
    await startVoice(D1);
    // 実行
    const result = await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => true, refreshComments });
    // 検証
    expect(result).toMatchObject(expected);
  });
});

describe("discardVoice", () => {
  // 行き先が無いときだけ捨てる（正常系）
  test("discard_voice", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    await startVoice(D1);
    // 実行
    discardVoice(() => true);
    const kept = readVoiceState().session?.key;
    discardVoice(() => false);
    // 検証
    expect(kept).toBe("D-1#");
    expect(readVoiceState().session).toBeNull();
    expect(readVoiceState().notice).toEqual({ kind: "discarded", text: VOICE_TEXT.discarded("D-1"), key: null });
  });
});

describe("dismissVoiceNotice", () => {
  // 通知を削除する（正常系）
  test("dismiss_voice_notice", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    await startVoice(D1);
    discardVoice(() => false);
    // 実行
    dismissVoiceNotice();
    // 検証
    expect(readVoiceState().notice).toBeNull();
  });
});

describe("takeVoiceResult", () => {
  // 1 回だけ受け取る（正常系）
  test("take_voice_result", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    await startVoice(D1);
    await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => false, refreshComments });
    // 実行
    const first = takeVoiceResult("D-1#");
    const second = takeVoiceResult("D-1#");
    // 検証
    expect(first?.kind).toBe("added");
    expect(second).toBeNull();
  });
});

describe("subscribeVoice", () => {
  // 変わるたびに呼び、やめた後は呼ばない（正常系）
  test("subscribe_voice", () => {
    // 準備
    const listener = vi.fn();
    const unsubscribe = subscribeVoice(listener);
    // 実行
    dismissVoiceNotice();
    unsubscribe();
    dismissVoiceNotice();
    // 検証
    expect(listener).toHaveBeenCalledTimes(1);
  });
});

describe("finishVoice の修正の入力", () => {
  // 修正の入力は押した終え方で書き込みを修正するか挿入だけにし、画面に無い間も下書きへ適用しない（正常系）
  test("finish_voice_when_review", async () => {
    for (const [finish, mounted, edit] of [
      ["submit", true, 200],
      ["submit", false, 200],
      ["insert", false, 200],
      ["submit", false, 500],
    ] as const) {
      // 準備
      resetVoiceStore();
      installFakeMedia();
      installFakeWakeLock();
      const api = stubVoiceApi({ edit });
      await startVoice(C1);
      // 実行
      const result = await finishVoice({ body: "確認: ", start: 4, end: 4, finish, mounted: () => mounted, refreshComments });
      // 検証
      expect(api.added).toEqual([]);
      expect(api.drafts).toEqual([]);
      if (finish === "insert") {
        expect(api.edited).toEqual([]);
        expect(readVoiceState().results["review:C-1"]?.kind).toBe("inserted");
        continue;
      }
      expect(api.edited).toEqual([{ id: "C-1", body: { body: "確認: 案 A にする" } }]);
      if (edit === 200 && mounted) expect(result.kind).toBe("edited");
      if (edit === 200 && !mounted) {
        expect(readVoiceState().results).toEqual({});
        expect(readVoiceState().notice).toBeNull();
      }
      if (edit !== 200) {
        expect(readVoiceState().results["review:C-1"]).toMatchObject({ kind: "failed", body: "確認: 案 A にする" });
        expect(readVoiceState().notice).toMatchObject({ kind: "failed", text: VOICE_TEXT.awayEditFailed(C1.label), key: "review:C-1" });
      }
    }
  });
});

describe("discardVoice の修正の入力", () => {
  // 無くなったコメントへの結果を削除する（正常系）
  test("discard_voice_when_review_result", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    await startVoice(C1);
    await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "insert", mounted: () => false, refreshComments });
    // 実行
    discardVoice((destination) => !("review" in destination && destination.review === "C-1"));
    // 検証
    expect(takeVoiceResult("review:C-1")).toBeNull();
  });
});

describe("voiceEditingOf", () => {
  // 録音中と結果待ちの修正の入力を返却する（正常系）
  test("voice_editing_of", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    await startVoice(C1);
    // 実行・検証
    expect(voiceEditingOf("thread")).toBe("C-1");
    expect(voiceEditingOf("review")).toBeNull();
    // 準備
    resetVoiceStore();
    await startVoice({ ...C1, view: "panel" as const });
    await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "insert", mounted: () => false, refreshComments });
    // 実行・検証
    expect(voiceEditingOf("panel")).toBe("C-1");
    // 準備
    resetVoiceStore();
    // 実行・検証
    expect(voiceEditingOf("panel")).toBeNull();
    // 準備
    await startVoice({ ...C1, view: "full" as const });
    // 実行・検証（詳細パネルと詳細の全画面は同じ画面）
    expect(voiceEditingOf("panel")).toBe("C-1");
  });
});

describe("openVoice", () => {
  // 購読へ向けた先と画面を通知する（正常系）
  test("open_voice", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    await startVoice({ ...C1, view: "panel" as const });
    const listener = vi.fn();
    const stop = onVoiceOpen(listener);
    // 実行
    const opened = [openVoice("review:C-1"), openVoice("review:C-1"), openVoice("review:C-9")];
    stop();
    openVoice("review:C-1");
    // 検証
    const target = { destination: C1.destination, view: "panel" };
    expect(opened).toEqual([target, target, null]);
    expect(listener.mock.calls).toEqual([[target], [target]]);
  });
});

describe("voiceInputOf", () => {
  // 通知せずに向けた先と画面を返却する（正常系）
  test("voice_input_of", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const destination = { target: "claude-md:/a/CLAUDE.md", loc: null };
    await startVoice({ ...C1, key: "claude-md:/a/CLAUDE.md#", destination, view: "panel" as const });
    const { session, notice } = readVoiceState();
    const listener = vi.fn();
    const stop = onVoiceOpen(listener);
    // 実行
    const found = [voiceInputOf("claude-md:/a/CLAUDE.md#"), voiceInputOf("claude-md:/b/CLAUDE.md#")];
    stop();
    // 検証
    expect(found).toMatchObject([{ destination, view: "panel" }, null]);
    expect(listener).not.toHaveBeenCalled();
    expect([readVoiceState().session, readVoiceState().notice]).toEqual([session, notice]);
  });
});

describe("onVoiceOpen", () => {
  // ほかの状態の変化では呼ばない（正常系）
  test("on_voice_open", () => {
    // 準備
    const listener = vi.fn();
    const stop = onVoiceOpen(listener);
    // 実行
    keepReviewBody({ id: "C-1", body: "了解しました" });
    dismissVoiceNotice();
    stop();
    // 検証
    expect(listener).not.toHaveBeenCalled();
  });
});

describe("reviewBodyOf", () => {
  /** C-1 の修正の入力の録音を戻す */
  const restoreC1 = async (): Promise<void> => {
    persist.listPersisted.mockResolvedValue([{ recording: persistedRecording({ key: C1.key, destination: C1.destination, view: C1.view, label: C1.label }), release: vi.fn() }]);
    await restoreVoice({ workspace: "W-1", exists: () => true });
  };

  /** C-1 を録音し、画面に無い間に文字起こしを終える */
  const finishAway = async (): Promise<void> => {
    await startVoice(C1);
    await finishVoice({ body: "確認: 至急、", start: 4, end: 4, finish: "insert", mounted: () => false, refreshComments });
  };

  // 結果・録音中の本文・残した文字の順に選ぶ（正常系）
  test.each([
    { name: "recording", status: 200, prepare: async () => { await startVoice(C1); }, expected: "確認: 至急、" },
    { name: "inserted", status: 200, prepare: finishAway, expected: "確認: 案 A にする至急、" },
    { name: "unavailable", status: 503, prepare: finishAway, expected: "確認: 至急、" },
    { name: "kept", status: 200, prepare: () => { keepReviewBody({ id: "C-1", body: "了解しました" }); return Promise.resolve(); }, expected: "了解しました" },
    { name: "none", status: 200, prepare: () => Promise.resolve(), expected: null },
    { name: "restored", status: 200, prepare: restoreC1, expected: null },
  ])("review_body_of ($name)", async ({ status, prepare, expected }) => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const replies: Record<number, object> = { 200: { text: "案 A にする" }, 503: { type: "about:blank", title: "Error", status: 503, detail: "x", reason: "stopped" } };
    stubVoiceApi({ transcribe: () => HttpResponse.json(replies[status], { status }) });
    await prepare();
    // 実行・検証
    expect(reviewBodyOf("C-1")).toBe(expected);
  });
});

describe("keepReviewBody", () => {
  // 残した文字を、破棄・削除・送信で消す（正常系）
  test.each([
    { name: "drop", act: () => { dropReviewBody("C-1"); }, expected: null },
    { name: "discard_review", act: () => { discardReviewVoice(["C-1"]); }, expected: null },
    { name: "discard", act: () => { discardVoice(() => false); }, expected: null },
    { name: "other", act: () => { discardReviewVoice(["C-2"]); }, expected: "了解しました" },
  ])("keep_review_body ($name)", ({ act, expected }) => {
    // 準備
    keepReviewBody({ id: "C-1", body: "了解" });
    keepReviewBody({ id: "C-1", body: "了解しました" });
    // 実行
    act();
    // 検証
    expect(reviewBodyOf("C-1")).toBe(expected);
  });
});

describe("dropReviewBody", () => {
  // 無い書き込みでは何もしない（正常系）
  test("drop_review_body", () => {
    // 準備
    keepReviewBody({ id: "C-1", body: "了解しました" });
    const before = readVoiceState().reviewBodies;
    // 実行
    dropReviewBody("C-2");
    // 検証
    expect(readVoiceState().reviewBodies).toBe(before);
  });
});

describe("syncVoiceBody", () => {
  // 向けた先が同じ場合のみ書き換える（正常系）
  test.each([
    { id: "C-1", expected: "了解しました" },
    { id: "C-2", expected: "確認: 至急、" },
  ])("sync_voice_body ($id)", async ({ id, expected }) => {
    // 準備
    vi.useFakeTimers();
    installFakeMedia();
    installFakeWakeLock();
    await startVoice(C1);
    vi.advanceTimersByTime(waitLimitMs("recording_sec"));
    // 実行
    syncVoiceBody({ id, body: "了解しました" });
    // 検証
    expect(readVoiceState().session?.phase).toBe("stalled");
    expect(reviewBodyOf("C-1")).toBe(expected);
  });
});

describe("isSameVoiceScreen", () => {
  // 詳細パネルと全画面を同じにする（正常系）
  test.each([
    { a: "panel" as const, b: "full" as const, expected: true },
    { a: "review" as const, b: "review" as const, expected: true },
    { a: "review" as const, b: "panel" as const, expected: false },
    { a: "thread" as const, b: "review" as const, expected: false },
  ])("is_same_voice_screen ($a, $b)", ({ a, b, expected }) => {
    // 実行・検証
    expect(isSameVoiceScreen({ a, b })).toBe(expected);
  });
});

describe("discardReviewVoice", () => {
  // 削除・送信した書き込みへの録音と結果を、再読み込みを待たずに捨てる（正常系）
  test("discard_review_voice", async () => {
    // 準備
    const media = installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    await startVoice(C1);
    // 実行
    discardReviewVoice(["C-1"]);
    // 検証
    expect(media.stoppedTracks()).toBe(1);
    expect(readVoiceState().session).toBeNull();
    expect(readVoiceState().notice).toEqual({ kind: "discarded", text: VOICE_TEXT.discarded("C-1"), key: null });
    // 準備
    resetVoiceStore();
    let respond: (() => void) | undefined;
    stubVoiceApi({ transcribe: () => new Promise<Response>((resolve) => { respond = () => { resolve(HttpResponse.json({ text: "案 A にする" })); }; }) });
    await startVoice(C1);
    const pending = finishVoice({ body: "確認: ", start: 4, end: 4, finish: "insert", mounted: () => false, refreshComments });
    await vi.waitFor(() => { expect(respond).toBeDefined(); }, WAIT_TIMEOUT_MS);
    // 実行
    discardReviewVoice(["C-1"]);
    respond?.();
    // 検証
    expect((await pending).kind).toBe("discarded");
    expect(readVoiceState().results).toEqual({});
    // 準備
    resetVoiceStore();
    stubVoiceApi();
    await startVoice(C1);
    await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "insert", mounted: () => false, refreshComments });
    // 実行
    discardReviewVoice(["C-1"]);
    // 検証
    expect(takeVoiceResult("review:C-1")).toBeNull();
    // 準備
    resetVoiceStore();
    await startVoice(C1);
    // 実行
    discardReviewVoice(["C-2"]);
    // 検証
    expect(readVoiceState().session?.key).toBe("review:C-1");
  });
});

describe("pauseVoice", () => {
  // 一時停止して経過の時間を止め、再開すると続きから進める（正常系）
  test("pause_voice", async () => {
    // 準備
    vi.useFakeTimers();
    const media = installFakeMedia();
    const wakeLock = installFakeWakeLock();
    await startVoice(D1);
    vi.advanceTimersByTime(2000);
    // 実行
    pauseVoice();
    vi.advanceTimersByTime(3000);
    const paused = { phase: readVoiceState().session?.phase, elapsed: readVoiceState().session?.elapsed };
    resumeVoice();
    vi.advanceTimersByTime(1000);
    // 検証
    expect(paused).toEqual({ phase: "paused", elapsed: 2 });
    expect(readVoiceState().session?.phase).toBe("recording");
    expect(readVoiceState().session?.elapsed).toBe(3);
    expect([media.pausedRecorders(), media.resumedRecorders()]).toEqual([1, 1]);
    expect(wakeLock.released()).toBe(0);
  });

  // 録音中でないときは何もしない（正常系）
  test("pause_voice_when_not_recording", async () => {
    // 準備
    const media = installFakeMedia();
    installFakeWakeLock();
    // 実行: 録音していない
    pauseVoice();
    // 検証
    expect(readVoiceState().session).toBeNull();
    // 準備: 文字起こし中
    const pending: { reply: ((response: Response) => void) | null } = { reply: null };
    stubVoiceApi({ transcribe: () => new Promise<Response>((resolve) => (pending.reply = resolve)) });
    await startVoice(D1);
    const finishing = finishVoice({ body: "", start: 0, end: 0, finish: "insert", mounted: () => true, refreshComments });
    await vi.waitFor(() => { expect(readVoiceState().session?.phase).toBe("transcribing"); }, WAIT_TIMEOUT_MS);
    // 実行
    pauseVoice();
    // 検証
    expect(readVoiceState().session?.phase).toBe("transcribing");
    expect(media.pausedRecorders()).toBe(0);
    await vi.waitFor(() => { expect(pending.reply).not.toBeNull(); }, WAIT_TIMEOUT_MS);
    pending.reply?.(HttpResponse.json({ text: "x" }));
    await finishing;
  });
});

describe("resumeVoice", () => {
  // 一時停止中でないときは何もしない（正常系）
  test("resume_voice", async () => {
    // 準備
    const media = installFakeMedia();
    installFakeWakeLock();
    await startVoice(D1);
    // 実行
    resumeVoice();
    // 検証
    expect(media.resumedRecorders()).toBe(0);
    expect(readVoiceState().session?.phase).toBe("recording");
  });
});

describe("finishVoice の一時停止", () => {
  // 一時停止中にも文字起こしできる（正常系）
  test("finish_voice_when_paused", async () => {
    // 準備
    const media = installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    await startVoice(D1);
    pauseVoice();
    // 実行
    const result = await finishVoice({ body: "", start: 0, end: 0, finish: "insert", mounted: () => true, refreshComments });
    // 検証
    expect(result.kind).toBe("inserted");
    expect(media.stoppedTracks()).toBe(1);
    expect(readVoiceState().session).toBeNull();
  });
});

/** D-1 への残した録音を 1 件戻す（exists は行き先があるか） */
const restoreD1 = async ({ exists, release = vi.fn() }: { exists: boolean; release?: ReturnType<typeof vi.fn> }) => {
  persist.listPersisted.mockResolvedValueOnce([{ recording: persistedRecording(), release }]);
  await restoreVoice({ workspace: "W-1", exists: () => exists });
  return release;
};

describe("startVoice の端末に残す録音", () => {
  // 断片を端末に残し、残せなくなったら通知して録音は続ける（正常系）
  test.each([
    ["saved", ["saved", "saved"], true],
    ["over-limit", ["saved", "over-limit"], true],
    ["unavailable", [], false],
  ] as const)("start_voice_when_persisted (%s)", async (name, results, available) => {
    // 準備
    const media = installFakeMedia({ peaks: [192], stopChunk: null });
    installFakeWakeLock();
    const handle = fakePersistHandle(results);
    persist.beginPersist.mockResolvedValue(available ? handle : null);
    // 実行
    await startVoice(D1);
    media.emitChunk(new Blob(["c1"]));
    media.emitChunk(new Blob(["c2"]));
    // 検証
    expect(media.startedWith()).toBeDefined();
    if (name === "saved") {
      await vi.waitFor(() => { expect(handle.append).toHaveBeenCalledTimes(2); }, WAIT_TIMEOUT_MS);
      expect(readVoiceState().notice).toBeNull();
      return;
    }
    await vi.waitFor(() => { expect(readVoiceState().notice?.kind).toBe("not-saved"); }, WAIT_TIMEOUT_MS);
    expect(readVoiceState().notice?.text).toBe(VOICE_TEXT.notSaved);
    expect(readVoiceState().session?.phase).toBe("recording");
  });

  // 残っている録音があるうちは新規の録音を始めない（正常系）
  test("start_voice_when_restored", async () => {
    // 準備
    await restoreD1({ exists: true });
    const media = installFakeMedia();
    installFakeWakeLock();
    // 実行
    await startVoice(D2);
    // 検証
    expect(media.startedWith()).toBeUndefined();
    expect(readVoiceState().session).toMatchObject({ key: "D-1#", phase: "restored" });
  });
});

describe("finishVoice の最後の断片", () => {
  // ✓ で止めた後に遅れて届く最後の断片も端末に残し、文字起こしに失敗しても録音の末尾が欠けない（異常系）
  test("finish_voice_when_last_chunk_late", async () => {
    // 準備
    const media = installFakeMedia({ peaks: [192], lateStop: true });
    installFakeWakeLock();
    const handle = fakePersistHandle();
    persist.beginPersist.mockResolvedValue(handle);
    stubVoiceApi({ transcribe: () => HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "x" }, { status: 502 }) });
    await startVoice(D1);
    media.emitChunk(new Blob(["c1"]));
    // 実行
    const result = await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => true, refreshComments });
    // 検証
    expect(result.kind).toBe("failed");
    await vi.waitFor(() => { expect(handle.append).toHaveBeenCalledTimes(2); }, WAIT_TIMEOUT_MS);
    const appended = await Promise.all(handle.append.mock.calls.map(([input]) => (input as { chunk: Blob }).chunk.text()));
    expect(appended).toEqual(["c1", "ab"]);
    expect(handle.remove).not.toHaveBeenCalled();
  });
});

describe("finishVoice の残っている録音", () => {
  // 残っている録音をつないで文字起こしし、成功したら削除、失敗したら残す（正常系）
  test.each([
    ["transcribed", 200],
    ["failed", 502],
  ] as const)("finish_voice_when_restored (%s)", async (_name, status) => {
    // 準備
    await restoreD1({ exists: true });
    const api = stubVoiceApi(status === 200 ? {} : { transcribe: () => HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "x" }, { status: 502 }) });
    // 実行
    const result = await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "submit", mounted: () => true, refreshComments });
    // 検証
    expect(persist.loadPersistedAudio).toHaveBeenCalledTimes(1);
    if (status === 200) {
      expect(result.kind).toBe("added");
      expect(api.added).toEqual([{ target: "D-1", loc: null, body: "確認: 案 A にする" }]);
      expect(persist.removePersisted).toHaveBeenCalledTimes(1);
      expect(readVoiceState().session).toBeNull();
      return;
    }
    expect(result.kind).toBe("failed");
    expect(persist.removePersisted).not.toHaveBeenCalled();
    expect(readVoiceState().session).toMatchObject({ phase: "restored", finishing: null });
  });

  // 別のタブへ切り替えて裏に回っている間に終わっても、押した終え方で処理する（正常系）
  test.each([
    { finish: "insert" as const, mounted: true, kind: "inserted", adds: 0, kept: undefined },
    { finish: "insert" as const, mounted: false, kind: "inserted", adds: 0, kept: "inserted" },
    { finish: "submit" as const, mounted: true, kind: "added", adds: 1, kept: undefined },
    { finish: "submit" as const, mounted: false, kind: "added", adds: 1, kept: "added" },
  ])("finish_voice_when_hidden ($finish, mounted: $mounted)", async ({ finish, mounted, kind, adds, kept }) => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    let respond: (() => void) | undefined;
    const api = stubVoiceApi({
      transcribe: () =>
        new Promise<Response>((resolve) => {
          respond = () => { resolve(HttpResponse.json({ text: "案 A にする" })); };
        }),
    });
    await startVoice(D1);
    const finishing = finishVoice({ body: "確認: ", start: 4, end: 4, finish, mounted: () => mounted, refreshComments });
    await vi.waitFor(() => { expect(respond).toBeDefined(); }, WAIT_TIMEOUT_MS);
    // 実行
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
    respond?.();
    const result = await finishing;
    Reflect.deleteProperty(document, "visibilityState");
    // 検証
    expect(result.kind).toBe(kind);
    expect(api.added).toHaveLength(adds);
    expect(readVoiceState().results["D-1#"]?.kind).toBe(kept);
  });
});

describe("restoreVoice", () => {
  // 行き先の有無で通知を分ける（正常系）
  test.each([
    { name: "exists", recording: {}, exists: true, restorable: true },
    { name: "missing", recording: {}, exists: false, restorable: false },
    { name: "outdated_rule", recording: { key: "local-rule#", destination: { target: "local-rule", loc: null } }, exists: true, restorable: false },
  ])("restore_voice ($name)", async ({ recording, exists, restorable }) => {
    // 準備
    persist.listPersisted.mockResolvedValueOnce([{ recording: persistedRecording(recording), release: vi.fn() }]);
    // 実行
    await restoreVoice({ workspace: "W-1", exists: () => exists });
    // 検証
    const { session, notice } = readVoiceState();
    expect(session?.phase).toBe("restored");
    expect(session?.elapsed).toBe(42);
    if (restorable) {
      expect(notice).toMatchObject({ kind: "restorable", key: "D-1#" });
      return;
    }
    expect(session?.restored?.orphan).toBe(true);
    expect(notice?.kind).toBe("orphan");
  });

  // 録音中は戻さず、取ったロックを解く（正常系）
  test("restore_voice_when_busy", async () => {
    // 準備: 録音中
    installFakeMedia();
    installFakeWakeLock();
    await startVoice(D1);
    // 実行
    await restoreVoice({ workspace: "W-1", exists: () => true });
    // 検証
    expect(persist.listPersisted).not.toHaveBeenCalled();
    // 準備: 戻す対象が 2 件
    resetVoiceStore();
    const first = vi.fn();
    const second = vi.fn();
    persist.listPersisted.mockResolvedValueOnce([
      { recording: persistedRecording(), release: first },
      { recording: persistedRecording({ id: "R-2", key: "D-2#", destination: { target: "D-2", loc: null }, startedAt: 2 }), release: second },
    ]);
    // 実行
    await restoreVoice({ workspace: "W-1", exists: () => true });
    // 検証
    expect(readVoiceState().session?.restored?.recording.id).toBe("R-1");
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});

describe("openRestoredVoice", () => {
  // 通知だけを削除する（正常系）
  test("open_restored_voice", async () => {
    // 準備
    await restoreD1({ exists: true });
    // 実行
    openRestoredVoice();
    // 検証
    expect(readVoiceState().notice).toBeNull();
    expect(readVoiceState().session?.phase).toBe("restored");
  });
});

describe("transcribeOrphanVoice", () => {
  // 結果を通知に出し、録音を削除する（正常系）
  test("transcribe_orphan_voice", async () => {
    // 準備
    await restoreD1({ exists: false });
    const api = stubVoiceApi();
    // 実行
    await transcribeOrphanVoice();
    // 検証
    expect(readVoiceState().notice).toMatchObject({ kind: "orphan-result", result: "案 A にする" });
    expect(persist.removePersisted).toHaveBeenCalledTimes(1);
    expect(api.added).toEqual([]);
    expect(readVoiceState().session).toBeNull();
  });

  // 失敗しても録音を残す（異常系）
  test("transcribe_orphan_voice_when_failed", async () => {
    // 準備
    await restoreD1({ exists: false });
    stubVoiceApi({ transcribe: () => HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "x" }, { status: 502 }) });
    // 実行
    await transcribeOrphanVoice();
    // 検証
    expect(readVoiceState().notice?.kind).toBe("orphan-failed");
    expect(persist.removePersisted).not.toHaveBeenCalled();
    expect(readVoiceState().session?.phase).toBe("restored");
  });
});

/** 偽の時計で D-1 の録音を始め、断片 c1 を 1 つ出してから途切れさせる（handle は端末に残すハンドル） */
const stallD1 = async () => {
  vi.useFakeTimers();
  const media = installFakeMedia({ peaks: [192], stopChunk: null });
  const wakeLock = installFakeWakeLock();
  const handle = fakePersistHandle();
  persist.beginPersist.mockResolvedValue(handle);
  await startVoice(D1);
  media.emitChunk(new Blob(["c1"]));
  await vi.advanceTimersByTimeAsync(waitLimitMs("recording_sec"));
  expect(readVoiceState().session?.phase).toBe("stalled");
  return { media, wakeLock, handle };
};

/** 文字起こしの要求の本文を記録し、status で応答する */
const stubTranscription = (status: 200 | 502) => {
  const bodies: string[] = [];
  server.use(
    http.post("/api/transcriptions", async ({ request }) => {
      bodies.push(await request.text());
      if (status !== 200) return HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status, detail: "x" }, { status });
      return HttpResponse.json({ text: "案 A にする" });
    }),
  );
  return bodies;
};

describe("startVoice の録音の途切れ", () => {
  // 断片が届かなくなったら録音が途切れたとして、途切れるまでの音声を残す（異常系）
  test.each(["waiting", "stalled", "paused"] as const)("start_voice_when_stalled (%s)", async (name) => {
    // 準備
    vi.useFakeTimers();
    const media = installFakeMedia({ peaks: [192], stopChunk: null });
    const wakeLock = installFakeWakeLock();
    const handle = fakePersistHandle();
    persist.beginPersist.mockResolvedValue(handle);
    await startVoice(D1);
    media.emitChunk(new Blob(["c1"]));
    // 実行
    if (name === "paused") pauseVoice();
    await vi.advanceTimersByTimeAsync(name === "waiting" ? waitLimitMs("recording_sec") - 1 : waitLimitMs("recording_sec"));
    // 検証
    if (name === "waiting") {
      expect(readVoiceState().session?.phase).toBe("recording");
      return;
    }
    if (name === "paused") {
      expect(readVoiceState().session?.phase).toBe("paused");
      return;
    }
    const { session, notice } = readVoiceState();
    // 経過の時間は途切れた時点の値（1 秒ごとのタイマーと見張りが同じ時刻に来たときの順で 1 秒ずれる）
    const elapsed = session?.elapsed ?? -1;
    expect(elapsed).toBeGreaterThanOrEqual(waitLimitMs("recording_sec") / 1000 - 1);
    expect(session?.phase).toBe("stalled");
    expect(await session?.stalledAudio?.text()).toBe("c1");
    expect(media.stoppedTracks()).toBe(1);
    expect(media.stoppedRecorders()).toBe(1);
    expect(wakeLock.released()).toBe(1);
    await vi.waitFor(() => { expect(handle.update).toHaveBeenCalledWith({ phase: "paused", elapsed }); }, WAIT_TIMEOUT_MS);
    expect(notice).toEqual({ kind: "stalled", key: "D-1#", text: VOICE_TEXT.stalled({ label: D1.label, elapsed: formatElapsed(elapsed) }) });
    // 実行: 遅れて断片が届く
    media.emitChunk(new Blob(["c2"]));
    await Promise.resolve();
    // 検証
    expect(handle.append).toHaveBeenCalledTimes(1);
  });
});

describe("cancelVoice の録音の途切れ", () => {
  // 途切れた録音を破棄する（正常系）
  test("cancel_voice_when_stalled", async () => {
    // 準備
    const { media, handle } = await stallD1();
    // 実行
    cancelVoice();
    // 検証
    expect(media.stoppedRecorders()).toBe(1);
    await vi.waitFor(() => { expect(handle.remove).toHaveBeenCalledTimes(1); }, WAIT_TIMEOUT_MS);
    expect(readVoiceState().session).toBeNull();
    expect(readVoiceState().notice).toBeNull();
  });

  // 録音を取り消したら再生を止めた通知を閉じる（正常系）
  test("cancel_voice_when_playback_blocked", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    await startVoice(D1);
    blockVoicePlayback();
    const blocked = readVoiceState().notice?.kind;
    // 実行
    cancelVoice();
    // 検証
    expect(blocked).toBe("playback-blocked");
    expect(readVoiceState().notice).toBeNull();
  });
});

describe("finishVoice の録音の途切れ", () => {
  // 途切れるまでの音声を文字起こしし、成功したら削除、失敗したら残す（正常系）
  test.each([200, 502] as const)("finish_voice_when_stalled (%s)", async (status) => {
    // 準備
    const { handle } = await stallD1();
    vi.useRealTimers();
    const bodies = stubTranscription(status);
    // 実行
    const result = await finishVoice({ body: "確認: ", start: 4, end: 4, finish: "insert", mounted: () => true, refreshComments });
    // 検証
    expect(bodies).toEqual(["c1"]);
    if (status === 200) {
      expect(result.kind).toBe("inserted");
      await vi.waitFor(() => { expect(handle.remove).toHaveBeenCalledTimes(1); }, WAIT_TIMEOUT_MS);
      expect(readVoiceState().session).toBeNull();
      expect(readVoiceState().notice).toBeNull();
      return;
    }
    expect(result.kind).toBe("failed");
    expect(handle.remove).not.toHaveBeenCalled();
    expect(readVoiceState().session?.phase).toBe("stalled");
    expect(readVoiceState().notice?.kind).toBe("stalled");
  });

  // 文字起こしへ回したら再生を止めた通知を閉じる（正常系）
  test("finish_voice_when_playback_blocked", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const pending: { reply: ((response: Response) => void) | null } = { reply: null };
    stubVoiceApi({ transcribe: () => new Promise<Response>((resolve) => (pending.reply = resolve)) });
    await startVoice(D1);
    blockVoicePlayback();
    // 実行
    const finishing = finishVoice({ body: "", start: 0, end: 0, finish: "insert", mounted: () => true, refreshComments });
    await vi.waitFor(() => { expect(pending.reply).not.toBeNull(); }, WAIT_TIMEOUT_MS);
    const whileTranscribing = { phase: readVoiceState().session?.phase, notice: readVoiceState().notice };
    pending.reply?.(HttpResponse.json({ text: "x" }));
    await finishing;
    // 検証
    expect(whileTranscribing).toEqual({ phase: "transcribing", notice: null });
    expect(readVoiceState().notice).toBeNull();
  });
});

/** D-1 の音声入力を phase の段階にする（null は音声入力が無い） */
const enterPhase = async (phase: "recording" | "paused" | "transcribing" | "restored" | "stalled" | null): Promise<(() => Promise<void>) | null> => {
  if (phase === null) return null;
  if (phase === "restored") {
    await restoreD1({ exists: true });
    return null;
  }
  if (phase === "stalled") {
    await stallD1();
    vi.useRealTimers();
    return null;
  }
  installFakeMedia();
  installFakeWakeLock();
  if (phase === "transcribing") {
    const pending: { reply: ((response: Response) => void) | null } = { reply: null };
    stubVoiceApi({ transcribe: () => new Promise<Response>((resolve) => (pending.reply = resolve)) });
    await startVoice(D1);
    const finishing = finishVoice({ body: "", start: 0, end: 0, finish: "insert", mounted: () => true, refreshComments });
    await vi.waitFor(() => { expect(pending.reply).not.toBeNull(); }, WAIT_TIMEOUT_MS);
    return async () => {
      pending.reply?.(HttpResponse.json({ text: "x" }));
      await finishing;
    };
  }
  await startVoice(D1);
  if (phase === "paused") pauseVoice();
  return null;
};

describe("blockVoicePlayback", () => {
  // 録音中・一時停止の間だけ通知する（正常系）
  test.each([
    ["recording", "playback-blocked"],
    ["paused", "playback-blocked"],
    ["transcribing", null],
    [null, null],
  ] as const)("block_voice_playback (%s)", async (phase, kind) => {
    // 準備
    const settle = await enterPhase(phase);
    // 実行
    blockVoicePlayback();
    // 検証
    expect(readVoiceState().notice?.kind ?? null).toBe(kind);
    if (kind !== null) expect(readVoiceState().notice).toEqual({ kind, text: VOICE_TEXT.playbackBlocked, key: null });
    if (phase === "recording") {
      // 実行: 閉じた後にもう一度押す
      dismissVoiceNotice();
      blockVoicePlayback();
      // 検証
      expect(readVoiceState().notice?.kind).toBe("playback-blocked");
    }
    await settle?.();
  });
});

describe("useVoiceMediaBlocked", () => {
  // 録音中・一時停止の間だけ真（正常系）
  test.each([
    ["recording", true],
    ["paused", true],
    ["transcribing", false],
    ["restored", false],
    ["stalled", false],
    [null, false],
  ] as const)("use_voice_media_blocked (%s)", async (phase, blocked) => {
    // 準備
    const settle = await enterPhase(phase);
    // 実行
    const { result } = renderHook(() => useVoiceMediaBlocked());
    // 検証
    expect(result.current).toBe(blocked);
    await settle?.();
  });
});

describe("voiceLogContext", () => {
  // 段階と録音の ID を返却する（正常系）
  test.each([
    [null, { phase: null, recordingId: null }],
    ["recording", { phase: "recording", recordingId: "R-1" }],
    ["paused", { phase: "paused", recordingId: "R-1" }],
    ["stalled", { phase: "paused", recordingId: "R-1" }],
    ["transcribing", { phase: "transcribing", recordingId: "R-1" }],
    ["restored", { phase: null, recordingId: "R-9" }],
  ] as const)("voice_log_context (%s)", async (phase, expected) => {
    // 準備（戻す録音は端末に残す録音と別の ID にする）
    persist.listPersisted.mockResolvedValueOnce([{ recording: persistedRecording({ id: "R-9" }), release: vi.fn() }]);
    const settle = await enterPhase(phase);
    // 実行・検証
    await vi.waitFor(() => { expect(voiceLogContext()).toEqual(expected); }, WAIT_TIMEOUT_MS);
    await settle?.();
  });
});

describe("読み込み直しの記録", () => {
  // 録音の操作で読み込み直しの記録を残す（正常系）
  test("voice_store_reload_log", async () => {
    // 準備
    server.use(http.post("/api/reload-log", () => HttpResponse.json({}, { status: 500 })));
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    const uninstall = installReloadLog(voiceLogContext);
    // 実行
    await startVoice(D1);
    pauseVoice();
    resumeVoice();
    const result = await finishVoice({ body: "", start: 0, end: 0, finish: "insert", mounted: () => true, refreshComments });
    uninstall();
    // 検証
    const buffered = JSON.parse(localStorage.getItem(workspaceKey({ key: RELOAD_LOG_KEY })) ?? "[]") as ReloadLogEntry[];
    expect(buffered.map((entry) => entry.event)).toEqual(["page_open", "recording_start", "recording_pause", "recording_resume", "finish_start", "finish_end"]);
    expect(buffered.at(-1)?.detail).toMatchObject({ kind: result.kind });
  });

  // 端末に残せなくなった記録は録音 1 回につき 1 件だけ残す（正常系）
  test("voice_store_reload_log_when_persist_stopped", async () => {
    // 準備
    server.use(http.post("/api/reload-log", () => HttpResponse.json({}, { status: 500 })));
    const media = installFakeMedia({ peaks: [192], stopChunk: null });
    installFakeWakeLock();
    const handle = fakePersistHandle(["saved", "over-limit", "over-limit"]);
    persist.beginPersist.mockResolvedValue(handle);
    const uninstall = installReloadLog(voiceLogContext);
    // 実行
    await startVoice(D1);
    media.emitChunk(new Blob(["c1"]));
    media.emitChunk(new Blob(["c2"]));
    media.emitChunk(new Blob(["c3"]));
    await vi.waitFor(() => { expect(handle.append).toHaveBeenCalledTimes(3); }, WAIT_TIMEOUT_MS);
    uninstall();
    // 検証
    const buffered = JSON.parse(localStorage.getItem(workspaceKey({ key: RELOAD_LOG_KEY })) ?? "[]") as ReloadLogEntry[];
    const stopped = buffered.filter((entry) => entry.event === "persist_stop");
    expect(stopped).toHaveLength(1);
    expect(stopped[0]?.detail).toEqual({ result: "over-limit" });
  });
});
