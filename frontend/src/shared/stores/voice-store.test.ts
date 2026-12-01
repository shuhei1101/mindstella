import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { VOICE_TEXT } from "@/shared/core/voice";
import {
  cancelVoice,
  discardReviewVoice,
  discardVoice,
  dismissVoiceNotice,
  subscribeVoice,
  finishVoice,
  pauseVoice,
  readVoiceState,
  resetVoiceStore,
  resumeVoice,
  startVoice,
  takeVoiceResult,
  voiceEditingOf,
} from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { server } from "@/testing/msw/server";

/** D-1 のコメントの入力 */
const D1 = { key: "D-1#", destination: { target: "D-1", loc: null }, view: "panel" as const, label: "D-1 へのコメント", selection: { start: 4, end: 4 } };

/** D-2 のコメントの入力 */
const D2 = { key: "D-2#", destination: { target: "D-2", loc: null }, view: "panel" as const, label: "D-2 へのコメント", selection: { start: 0, end: 0 } };

/** C-1 への返信の修正の入力（スレッドの画面） */
const C1 = { key: "review:C-1", destination: { review: "C-1", thread: "TH-1", target: null }, view: "thread" as const, label: "TH-1 への返信の修正", selection: { start: 4, end: 4 } };

beforeEach(() => {
  resetVoiceStore();
});

afterEach(() => {
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
  vi.useRealTimers();
});

/** 文字起こしの応答を差し替え、レビュー中への追加・すぐ送信する・下書きの保存の本文を記録する */
const stubVoiceApi = (options: { transcribe?: () => Response | Promise<Response>; comments?: number; drafts?: number; edit?: number } = {}) => {
  const added: unknown[] = [];
  const sent: unknown[] = [];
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
      const status = options.comments ?? 201;
      if (status !== 201) return HttpResponse.json({ type: "about:blank", title: "Error", status, detail: "x" }, { status });
      return HttpResponse.json({ id: "C-1", created: "2026-11-14T00:00:00+00:00", count: 1 }, { status: 201 });
    }),
    http.post("/api/comments/send-now", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json({ sent: "t", thread: "TH-1", post: "TH-1-1", entered: true }, { status: 201 });
    }),
    http.put("/api/drafts", async ({ request }) => {
      drafts.push(await request.json());
      const status = options.drafts ?? 200;
      if (status !== 200) return HttpResponse.json({ type: "about:blank", title: "Error", status, detail: "x" }, { status });
      return HttpResponse.json({ ok: true });
    }),
  );
  return { added, sent, drafts, edited };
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
  // 挙動で分ける（正常系）
  test("finish_voice", async () => {
    for (const [action, kind] of [
      ["review", "reviewed"],
      ["insert", "inserted"],
      ["send", "sent"],
    ] as const) {
      // 準備
      installFakeMedia();
      installFakeWakeLock();
      const api = stubVoiceApi();
      await startVoice(D1);
      // 実行
      const result = await finishVoice({ body: "確認: ", start: 4, end: 4, action, mounted: () => true });
      // 検証
      expect(result.kind).toBe(kind);
      expect(api.added).toEqual(action === "review" ? [{ target: "D-1", loc: null, body: "確認: 案 A にする" }] : []);
      expect(api.sent).toEqual(action === "send" ? [{ target: "D-1", loc: null, body: "確認: 案 A にする" }] : []);
      expect(result.body).toBe(action === "insert" ? "確認: 案 A にする" : "");
      if (action === "insert") expect(result.caret).toBe(11);
      expect(readVoiceState().session).toBeNull();
    }
  });

  // 入力欄が画面に無い間に終わったら下書きへ適用し、失敗だけ通知する（正常系）
  test("finish_voice_when_unmounted", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi();
    await startVoice(D1);
    // 実行
    await finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => false });
    // 検証
    expect(readVoiceState().results["D-1#"]?.kind).toBe("reviewed");
    expect(readVoiceState().notice).toBeNull();
    // 準備
    resetVoiceStore();
    const failing = stubVoiceApi({ comments: 500 });
    await startVoice(D1);
    // 実行
    await finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => false });
    // 検証
    expect(failing.drafts).toEqual([{ target: "D-1", loc: null, body: "確認: 案 A にする" }]);
    expect(readVoiceState().notice).toEqual({ kind: "failed", text: VOICE_TEXT.awayReviewFailed("D-1 へのコメント"), key: "D-1#" });
    // 準備
    resetVoiceStore();
    stubVoiceApi({ comments: 500, drafts: 500 });
    await startVoice(D1);
    // 実行
    await finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => false });
    // 検証
    expect(readVoiceState().results["D-1#"]?.kind).toBe("failed");
    expect(readVoiceState().notice).toEqual({ kind: "failed", text: VOICE_TEXT.awayReviewFailed("D-1 へのコメント"), key: "D-1#" });
  });

  // 文字起こし中に行き先が無くなって録音を捨てたら、溜めず・下書きも通知も適用しない（正常系）
  test("finish_voice_when_discarded", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    let respond: (() => void) | undefined;
    const api = stubVoiceApi({
      transcribe: () =>
        new Promise<Response>((resolve) => {
          respond = () => resolve(HttpResponse.json({ text: "案 A にする" }));
        }),
    });
    await startVoice(D1);
    const finishing = finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => false });
    await vi.waitFor(() => expect(respond).toBeDefined());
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

  // 文字起こしと追加・送信の失敗（異常系）
  test("finish_voice_when_failed", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubVoiceApi({
      transcribe: () => HttpResponse.json({ type: "about:blank", title: "Service Unavailable", status: 503, detail: "止まっています", reason: "stopped" }, { status: 503 }),
    });
    await startVoice(D1);
    // 実行
    const unavailable = await finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => true });
    // 検証
    expect(unavailable).toMatchObject({ kind: "unavailable", reason: "stopped" });
    // 準備
    stubVoiceApi({ transcribe: () => HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "失敗の理由" }, { status: 502 }) });
    await startVoice(D1);
    // 実行
    const failed = await finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => true });
    // 検証
    expect(failed).toMatchObject({ kind: "failed", body: "確認: " });
    // 準備
    stubVoiceApi({ comments: 500 });
    await startVoice(D1);
    // 実行
    const reviewFailed = await finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => true });
    // 検証
    expect(reviewFailed).toMatchObject({ kind: "failed", body: "確認: 案 A にする", detail: VOICE_TEXT.reviewFailed });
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
    await finishVoice({ body: "確認: ", start: 4, end: 4, action: "review", mounted: () => false });
    // 実行
    const first = takeVoiceResult("D-1#");
    const second = takeVoiceResult("D-1#");
    // 検証
    expect(first?.kind).toBe("reviewed");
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
  // 修正の入力は挿入だけにし、画面に無い間も下書きへ適用しない（正常系）
  test("finish_voice_when_review", async () => {
    for (const [action, mounted, edit] of [
      ["send", true, 200],
      ["review", false, 200],
      ["insert", false, 200],
      ["review", false, 500],
    ] as const) {
      // 準備
      resetVoiceStore();
      installFakeMedia();
      installFakeWakeLock();
      const api = stubVoiceApi({ edit });
      await startVoice(C1);
      // 実行
      const result = await finishVoice({ body: "確認: ", start: 4, end: 4, action, mounted: () => mounted });
      // 検証
      expect(api.sent).toEqual([]);
      expect(api.added).toEqual([]);
      expect(api.drafts).toEqual([]);
      if (action === "insert") {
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
    await finishVoice({ body: "確認: ", start: 4, end: 4, action: "insert", mounted: () => false });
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
    await finishVoice({ body: "確認: ", start: 4, end: 4, action: "insert", mounted: () => false });
    // 実行・検証
    expect(voiceEditingOf("panel")).toBe("C-1");
    // 準備
    resetVoiceStore();
    // 実行・検証
    expect(voiceEditingOf("panel")).toBeNull();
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
    const pending = finishVoice({ body: "確認: ", start: 4, end: 4, action: "insert", mounted: () => false });
    await vi.waitFor(() => { expect(respond).toBeDefined(); });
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
    await finishVoice({ body: "確認: ", start: 4, end: 4, action: "insert", mounted: () => false });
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
    const finishing = finishVoice({ body: "", start: 0, end: 0, action: "insert", mounted: () => true });
    await vi.waitFor(() => expect(readVoiceState().session?.phase).toBe("transcribing"));
    // 実行
    pauseVoice();
    // 検証
    expect(readVoiceState().session?.phase).toBe("transcribing");
    expect(media.pausedRecorders()).toBe(0);
    await vi.waitFor(() => expect(pending.reply).not.toBeNull());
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
    const result = await finishVoice({ body: "", start: 0, end: 0, action: "insert", mounted: () => true });
    // 検証
    expect(result.kind).toBe("inserted");
    expect(media.stoppedTracks()).toBe(1);
    expect(readVoiceState().session).toBeNull();
  });
});
