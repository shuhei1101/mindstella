import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { takeRequestedPost } from "@/shared/core/thread-ids";
import { threadsQuery } from "@/shared/hooks/preview-queries";
import { useThreadLinks } from "@/shared/hooks/use-thread-links";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

/** TH-1 を返却し、呼び出しの回数を数える */
const stubThreads = (): { count: number } => {
  const calls = { count: 0 };
  server.use(
    http.get("*/api/threads", () => {
      calls.count += 1;
      return HttpResponse.json({ threads: [{ id: "TH-1", summary: "保存先", status: "open", posts: [{ id: "TH-1-1" }] }] });
    }),
  );
  return calls;
};

/** URL の search のうち、開いたパネルとスレッド */
const openedOf = (search: string): { panel: string | null; thread: string | null } => {
  const params = new URLSearchParams(search);
  return { panel: params.get("panel"), thread: params.get("thread") };
};

afterEach(() => {
  document.body.replaceChildren();
  // 記録を次のテストに残さない
  takeRequestedPost("TH-1");
});

describe("useThreadLinks", () => {
  // 外枠が読み込んだスレッドのみを検索する（正常系）
  test.each([
    { loaded: false, title: undefined, count: 0 },
    { loaded: true, title: "保存先", count: 1 },
  ])("use_thread_links loaded=$loaded", async ({ loaded, title, count }) => {
    // 準備
    const calls = stubThreads();
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useThreadLinks });
    // 実行
    if (loaded) await act(() => queryClient.query(threadsQuery()));
    // 検証
    await waitFor(() => { expect(result.current.threads !== null).toBe(loaded); });
    expect(result.current.threads?.("TH-1")?.title).toBe(title);
    expect(calls.count).toBe(count);
  });

  // スレッドを開き、書き込みの ID では書き込みへ移動する（正常系）
  test.each([
    { postId: null, focused: false },
    { postId: "TH-1-2", focused: true },
  ])("use_thread_links_when_open $postId", async ({ postId, focused }) => {
    // 準備
    const post = document.createElement("article");
    post.dataset["postId"] = "TH-1-2";
    post.tabIndex = -1;
    // jsdom は scrollIntoView を持たないため、呼び出しのみを受ける
    post.scrollIntoView = vi.fn();
    const { result, history } = await renderPreviewHook({ path: "/", useHook: useThreadLinks });
    document.body.append(post);
    // 実行
    act(() => { result.current.onOpenThread({ threadId: "TH-1", postId }); });
    // 検証
    await waitFor(() => { expect(openedOf(history.location.search)).toEqual({ panel: "comments", thread: "TH-1" }); });
    await act(() => new Promise((resolve) => { requestAnimationFrame(() => { requestAnimationFrame(resolve); }); }));
    expect(document.activeElement === post).toBe(focused);
  });

  // 再描画の後も同じ関数で、最新の画面から開く（正常系）
  test("use_thread_links_when_rerendered", async () => {
    // 準備
    const { result, history } = await renderPreviewHook({ path: "/", useHook: useThreadLinks });
    const first = result.current.onOpenThread;
    act(() => { first({ threadId: "TH-1", postId: null }); });
    await waitFor(() => { expect(openedOf(history.location.search).thread).toBe("TH-1"); });
    // 実行
    act(() => { first({ threadId: "TH-2", postId: null }); });
    // 検証
    await waitFor(() => { expect(openedOf(history.location.search).thread).toBe("TH-2"); });
    expect(result.current.onOpenThread).toBe(first);
  });
});
