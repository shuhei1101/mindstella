import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { AppError } from "@/shared/core/app-error";
import { useAddComment, useRemoveComment, useSaveDraft, useSendComments, useUpdateComment } from "@/shared/hooks/use-comments";
import { readVoiceState, resetVoiceStore, startVoice } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";
import { useQuery } from "@tanstack/react-query";
import { commentsQuery } from "@/shared/hooks/preview-queries";
import { gateRefetch } from "@/testing/gated-get";

const queryKeys = (spy: { mock: { calls: unknown[][] } }) => spy.mock.calls.map(([filters]) => (filters as { queryKey?: unknown } | undefined)?.queryKey);

afterEach(() => {
  vi.useRealTimers();
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
});

/** C-1 の修正の入力で録音を始める */
const recordReviewEdit = async (): Promise<void> => {
  installFakeMedia();
  installFakeWakeLock();
  await startVoice({ key: "review:C-1", destination: { review: "C-1", thread: "TH-1", target: null }, view: "review", label: "TH-1 への返信の修正", body: "", selection: { start: 0, end: 0 } });
};

describe("useAddComment", () => {
  // 再読み込みする（正常系）
  test("use_add_comment", async () => {
    // 準備
    server.use(http.post("/api/comments", () => HttpResponse.json({ id: "C-3", created: "2026-11-01T00:00:00+00:00", count: 3 }, { status: 201 })));
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useAddComment });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    await act(() => result.current.mutateAsync({ target: "D-1", loc: null, body: "本文" }));
    // 検証
    expect(queryKeys(invalidate)).toContainEqual(["/api/comments"]);
  });

  // 届かない（異常系）
  test("use_add_comment_when_unreachable", async () => {
    // 準備
    server.use(http.post("/api/comments", () => HttpResponse.error()));
    const { result } = await renderPreviewHook({ path: "/", useHook: useAddComment });
    // 実行
    const error = await result.current.mutateAsync({ target: "D-1", loc: null, body: "本文" }).catch((reason: unknown) => reason);
    // 検証
    expect(error).not.toBeInstanceOf(AppError);
    expect(error).toBeInstanceOf(Error);
  });

  // 再読み込みが終わるまで pending（正常系）
  test("use_add_comment_pending_until_refetched", async () => {
    // 準備
    const gate = gateRefetch({ path: "*/api/comments", body: { items: [], drafts: [] } });
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ query: useQuery(commentsQuery()), add: useAddComment() }) });
    await waitFor(() => { expect(result.current.query.isSuccess).toBe(true); });
    // 実行
    act(() => { void result.current.add.mutateAsync({ target: "D-1", loc: null, body: "本文" }); });
    // 検証
    await waitFor(() => { expect(gate.gets).toBe(2); });
    expect(result.current.add.isPending).toBe(true);
    act(() => { gate.release(); });
    await waitFor(() => { expect(result.current.add.isPending).toBe(false); });
  });
});

describe("useAddComment の案の選択", () => {
  // 案の選択を溜める（正常系）
  test("use_add_comment_when_choice", async () => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.post("/api/comments", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "C-3", created: "2026-11-01T00:00:00+00:00", count: 1 }, { status: 201 });
      }),
    );
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useAddComment });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    await act(() => result.current.mutateAsync({ target: "D-1", choice: { key: "B" } }));
    // 検証
    expect(bodies).toEqual([{ target: "D-1", choice: { key: "B" } }]);
    expect(queryKeys(invalidate)).toEqual(expect.arrayContaining([["/api/comments"]]));
  });
});

describe("useUpdateComment", () => {
  // 箇所を解除（正常系）
  test("use_update_comment", async () => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.patch("/api/comments/:id", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "C-1", body: "本文", loc: null });
      }),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useUpdateComment });
    // 実行
    await act(() => result.current.mutateAsync({ id: "C-1", loc: null }));
    // 検証
    expect(bodies).toEqual([{ loc: null }]);
  });
});

describe("useUpdateComment の案の選択", () => {
  // 案の選択を選び直す（正常系）
  test("use_update_comment_when_choice", async () => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.patch("/api/comments/:id", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "C-1", body: null, loc: null, choice: { key: "A" } });
      }),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useUpdateComment });
    // 実行
    await act(() => result.current.mutateAsync({ id: "C-1", choice: { key: "A" } }));
    // 検証
    expect(bodies).toEqual([{ choice: { key: "A" } }]);
  });
});

describe("useRemoveComment の案の選択", () => {
  // 案の選択を削除すると選んだ案を返却する（正常系）
  test("use_remove_comment_when_choice", async () => {
    // 準備
    server.use(http.delete("/api/comments/:id", () => HttpResponse.json({ id: "C-1", target: "D-1", loc: null, body: null, choice: { key: "B" }, created: "2026-11-01T00:00:00+00:00", count: 0 })));
    const { result } = await renderPreviewHook({ path: "/", useHook: useRemoveComment });
    // 実行
    const removed = await act(() => result.current.mutateAsync("C-1"));
    // 検証
    expect(removed).toMatchObject({ choice: { key: "B" } });
  });
});

describe("useRemoveComment", () => {
  // 中身を返却する（正常系）
  test("use_remove_comment", async () => {
    // 準備
    server.use(http.delete("/api/comments/:id", () => HttpResponse.json({ id: "C-1", target: "D-1", loc: null, body: "本文", created: "2026-11-01T00:00:00+00:00", count: 1 })));
    const { result } = await renderPreviewHook({ path: "/", useHook: useRemoveComment });
    // 実行
    const removed = await act(() => result.current.mutateAsync("C-1"));
    // 検証
    expect(removed).toMatchObject({ id: "C-1", created: "2026-11-01T00:00:00+00:00" });
  });
});

describe("useSendComments", () => {
  // 再読み込みする（正常系）
  test("use_send_comments", async () => {
    // 準備
    server.use(http.post("/api/comments/send", () => HttpResponse.json({ sent: "2026-11-01T00:00:00+00:00", items: [], entered: true }, { status: 201 })));
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useSendComments });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    await act(() => result.current.mutateAsync(["C-1"]));
    // 検証
    expect(queryKeys(invalidate)).toEqual(expect.arrayContaining([["/api/comments"], ["/api/threads"], ["session"]]));
  });

  // 箇所が合わない（異常系）
  test("use_send_comments_when_stale", async () => {
    // 準備
    server.use(
      http.post("/api/comments/send", () =>
        HttpResponse.json(
          { type: "about:blank", title: "Conflict", status: 409, detail: "箇所が合いません", stale: [{ id: "C-1", reason: "本文の 3 行目がありません" }] },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useSendComments });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    const error = await result.current.mutateAsync(["C-1"]).catch((reason: unknown) => reason);
    // 検証
    expect(error).toBeInstanceOf(AppError);
    expect((error as AppError).body).toMatchObject({ stale: [{ id: "C-1" }] });
    expect(queryKeys(invalidate)).not.toContainEqual(["/api/comments"]);
  });
});

describe("useSaveDraft", () => {
  // 止まってから送信する（正常系）
  test("use_save_draft", async () => {
    // 準備
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const bodies: unknown[] = [];
    server.use(
      http.put("/api/drafts", async ({ request }) => {
        bodies.push(await request.json());
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useSaveDraft });
    // 実行
    act(() => {
      result.current({ draft: { target: "D-1", loc: null, thread: null, body: "一" } });
      result.current({ draft: { target: "D-1", loc: null, thread: null, body: "一二" } });
      result.current({ draft: { target: "D-1", loc: null, thread: null, body: "一二三" } });
    });
    await act(() => vi.advanceTimersByTimeAsync(600));
    // 検証
    await waitFor(() => { expect(bodies).toEqual([{ target: "D-1", loc: null, thread: null, body: "一二三" }]); });
  });
});

describe("useRemoveComment の修正の入力", () => {
  // 修正の入力で録音中の書き込みを削除すると、再読み込みを待たずに録音を捨てる（正常系）
  test("use_remove_comment_when_review_voice", async () => {
    // 準備
    await recordReviewEdit();
    server.use(http.delete("/api/comments/:id", () => HttpResponse.json({ id: "C-1", thread: "TH-1", target: null, loc: null, body: "本文", created: "2026-11-01T00:00:00+00:00", count: 0 })));
    const { result } = await renderPreviewHook({ path: "/", useHook: useRemoveComment });
    // 実行
    await act(() => result.current.mutateAsync("C-1"));
    // 検証
    expect(readVoiceState().session).toBeNull();
    expect(readVoiceState().notice?.kind).toBe("discarded");
  });
});

describe("useSendComments の修正の入力", () => {
  // 修正の入力で録音中の書き込みを送信すると、録音を捨てる（正常系）
  test("use_send_comments_when_review_voice", async () => {
    // 準備
    await recordReviewEdit();
    server.use(http.post("/api/comments/send", () => HttpResponse.json({ sent: "2026-11-01T00:00:00+00:00", items: [], entered: true }, { status: 201 })));
    const { result } = await renderPreviewHook({ path: "/", useHook: useSendComments });
    // 実行
    await act(() => result.current.mutateAsync(["C-1"]));
    // 検証
    expect(readVoiceState().session).toBeNull();
    expect(readVoiceState().notice?.kind).toBe("discarded");
  });
});
