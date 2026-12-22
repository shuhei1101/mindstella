import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { CommentScope } from "@/features/detail/detail-panel/components/comment-scope";
import { commentsQuery, threadsQuery } from "@/shared/hooks/preview-queries";
import { failLibraries, holdLibraries, releaseLibraries } from "@/testing/libraries";
import { server } from "@/testing/msw/server";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

afterEach(() => { act(() => { releaseLibraries(); }); });

/** 本文を指す箇所と、値 `lead` を指す箇所 */
const BODY_LOC = { kind: "body", quote: "決め方", prefix: "", suffix: "" };
const LEAD_LOC = { kind: "value", key: "lead", quote: "決め方", prefix: "", suffix: "" };
const CREATED = "2026-11-01T00:00:00+00:00";

/** D-1 の本文と `lead` のそれぞれに、レビュー中のコメントとスレッドを 1 件ずつ返却し、スレッドの呼び出しの回数を数える */
const stubComments = (): { threads: number } => {
  const calls = { threads: 0 };
  const items = [
    { id: "C-1", target: "D-1", loc: BODY_LOC, body: "本文へ", thread: null, created: CREATED },
    { id: "C-2", target: "D-1", loc: LEAD_LOC, body: "値へ", thread: null, created: CREATED },
  ];
  const threads = [
    { id: "TH-1", target: "D-1", loc: BODY_LOC, summary: "本文", status: "open", posts: [{ id: "TH-1-1", author: "user", body: "本文のスレッド", created: CREATED, seen: true }] },
    { id: "TH-2", target: "D-1", loc: LEAD_LOC, summary: "値", status: "open", posts: [{ id: "TH-2-1", author: "user", body: "値のスレッド", created: CREATED, seen: true }] },
  ];
  server.use(
    http.get("*/api/comments", () => HttpResponse.json({ items, drafts: [] })),
    http.get("*/api/threads", () => {
      calls.threads += 1;
      return HttpResponse.json({ threads });
    }),
  );
  return calls;
};

/** 段落を包んで描く */
const renderScope = (valueKey: string | null) => {
  const queryClient = new QueryClient();
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <CommentScope id="D-1" valueKey={valueKey}>
        <p>決め方の文</p>
      </CommentScope>
    </QueryClientProvider>,
  );
  const scope = () => container.querySelector<HTMLElement & { comments: { id: string }[] }>("mdmark-comments");
  return { container, queryClient, scope };
};

describe("CommentScope", () => {
  // 指定した箇所のコメントとスレッドのみを、コメント・スレッドの順に指定する（正常系）
  test.each([
    { valueKey: null, ids: ["C-1", "TH-1"] },
    { valueKey: "lead", ids: ["C-2", "TH-2"] },
  ])("comment_scope $valueKey", async ({ valueKey, ids }) => {
    // 準備
    stubComments();
    const { queryClient, scope } = renderScope(valueKey);
    // 実行（プレビューの外枠によるスレッドの読み込み）
    await act(() => queryClient.query(threadsQuery()));
    // 検証
    await waitFor(() => { expect(scope()?.comments.map(({ id }) => id)).toEqual(ids); });
    expect(scope()).toHaveTextContent("決め方の文");
  });

  // スレッドの読み込みを始めない（正常系）
  test("comment_scope_when_threads_not_loaded", async () => {
    // 準備
    const calls = stubComments();
    // 実行
    const { scope } = renderScope(null);
    // 検証
    await waitFor(() => { expect(scope()?.comments.map(({ id }) => id)).toEqual(["C-1"]); });
    expect(calls.threads).toBe(0);
  });

  // mdmark を読み込み終えるまで包まない（正常系）
  test.each([
    { state: "loading", prepare: holdLibraries },
    { state: "failed", prepare: failLibraries },
  ])("comment_scope_when_library_not_ready $state", async ({ prepare }) => {
    // 準備
    stubComments();
    prepare(["mdmark"]);
    // 実行
    const { container, queryClient, scope } = renderScope(null);
    await waitFor(() => { expect(queryClient.getQueryState(commentsQuery().queryKey)?.status).toBe("success"); });
    // 検証
    expect(scope()).toBeNull();
    expect(container).toHaveTextContent("決め方の文");
  });
});
