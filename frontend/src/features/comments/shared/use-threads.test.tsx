import { act, waitFor } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { useMarkThreadSeen, useSetThreadStatus } from "@/features/comments/shared/use-threads";
import { AppError } from "@/shared/core/app-error";
import { threadsQuery } from "@/shared/hooks/preview-queries";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";
import { useQuery } from "@tanstack/react-query";
import { gateRefetch } from "@/testing/gated-get";

const queryKeys = (spy: { mock: { calls: unknown[][] } }) => spy.mock.calls.map(([filters]) => (filters as { queryKey?: unknown } | undefined)?.queryKey);

const unseenThreads = {
  threads: [{ id: "TH-1", status: "open", summary: "", tags: [], target: null, loc: null, events: [], keep: null, posts: [{ id: "TH-1-1", author: "ai", body: "質問", created: "2026-11-01T00:00:00+00:00", seen: false }] }],
};

describe("useSetThreadStatus", () => {
  // 再読み込みする（正常系）
  test("use_set_thread_status", async () => {
    // 準備
    server.use(http.patch("/api/threads/:id", () => HttpResponse.json({ id: "TH-1", status: "closed", kept: false, changed: true })));
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useSetThreadStatus });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    await act(() => result.current.mutateAsync({ id: "TH-1", status: "closed", reason: "決まった" }));
    // 検証
    expect(queryKeys(invalidate)).toContainEqual(["/api/threads"]);
  });

  // 保持の付与と解除を送信する（正常系）
  test.each([{ status: "keep" as const }, { status: "open" as const }])("use_set_thread_status_when_keep (status: $status)", async ({ status }) => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.patch("/api/threads/:id", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "TH-1", status: "open", kept: status === "keep", changed: true });
      }),
    );
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useSetThreadStatus });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    await act(() => result.current.mutateAsync({ id: "TH-1", status, reason: null }));
    // 検証
    expect(bodies).toEqual([{ status, reason: null }]);
    expect(queryKeys(invalidate)).toContainEqual(["/api/threads"]);
  });

  // エラーの detail（異常系）
  test("use_set_thread_status_when_error", async () => {
    // 準備
    server.use(
      http.patch("/api/threads/:id", () =>
        HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "スレッドが見つかりません" }, { status: 409, headers: { "Content-Type": "application/problem+json" } }),
      ),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useSetThreadStatus });
    // 実行
    const error = await result.current.mutateAsync({ id: "TH-1", status: "closed", reason: null }).catch((reason: unknown) => reason);
    // 検証
    expect(error).toBeInstanceOf(AppError);
    expect((error as AppError).message).toBe("スレッドが見つかりません");
  });

  // 再読み込みが終わるまで pending（正常系）
  test("use_set_thread_status_pending_until_refetched", async () => {
    // 準備
    server.use(http.patch("/api/threads/:id", () => HttpResponse.json({ id: "TH-1", status: "closed", kept: false, changed: true })));
    const gate = gateRefetch({ path: "*/api/threads", body: { threads: [] } });
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ query: useQuery(threadsQuery()), set: useSetThreadStatus() }) });
    await waitFor(() => { expect(result.current.query.isSuccess).toBe(true); });
    // 実行
    act(() => { void result.current.set.mutateAsync({ id: "TH-1", status: "closed", reason: null }); });
    // 検証
    await waitFor(() => { expect(gate.gets).toBe(2); });
    expect(result.current.set.isPending).toBe(true);
    act(() => { gate.release(); });
    await waitFor(() => { expect(result.current.set.isPending).toBe(false); });
  });
});

describe("useMarkThreadSeen", () => {
  // マーカーをすぐ削除する（正常系）
  test("use_mark_thread_seen", async () => {
    // 準備
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseenThreads)),
      http.post("/api/threads/:id/seen", async () => {
        await delay("infinite");
        return HttpResponse.json({ id: "TH-1", seen: ["TH-1-1"] });
      }),
    );
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useMarkThreadSeen });
    await queryClient.query(threadsQuery());
    // 実行
    act(() => {
      result.current.mutate("TH-1");
    });
    // 検証
    await waitFor(() => {
      const data = queryClient.getQueryData<{ data: typeof unseenThreads }>(threadsQuery().queryKey);
      expect(data?.data.threads[0]?.posts[0]?.seen).toBe(true);
    });
  });

  // 失敗したら再読み込みする（異常系）
  test("use_mark_thread_seen_when_error", async () => {
    // 準備
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseenThreads)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "書けません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })),
    );
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useMarkThreadSeen });
    await queryClient.query(threadsQuery());
    // 実行
    await act(async () => {
      await result.current.mutateAsync("TH-1").catch(() => undefined);
    });
    // 検証
    await waitFor(() => {
      const data = queryClient.getQueryData<{ data: typeof unseenThreads }>(threadsQuery().queryKey);
      expect(data?.data.threads[0]?.posts[0]?.seen).toBe(false);
    });
  });
});
