import { afterEach, describe, expect, test, vi } from "vitest";

import { requestPost, resolveThreadId, revealPost, takeRequestedPost, threadLookupOf } from "@/shared/core/thread-ids";
import { holdFrames } from "@/testing/held-frames";
import { waitLimitMs } from "@/shared/core/wait-limits";

/** 見本のスレッド（書き込みを 2 件持つオープンの TH-1 と、タイトルも書き込みも無いクローズの TH-2） */
const lookup = threadLookupOf([
  { id: "TH-1", summary: "保存先", status: "open", posts: [{ id: "TH-1-1" }, { id: "TH-1-2" }] },
  { id: "TH-2", summary: null, status: "closed", posts: [] },
]);

/** 書き込みの要素を文書に追加する */
const appendPost = (id: string) => {
  const post = document.createElement("article");
  post.dataset["postId"] = id;
  post.tabIndex = -1;
  // jsdom は scrollIntoView を持たないため、呼び出しのみを受ける
  const scrollIntoView = vi.fn();
  post.scrollIntoView = scrollIntoView;
  document.body.append(post);
  return { post, scrollIntoView };
};

afterEach(() => {
  document.body.replaceChildren();
  // 記録を次のテストに残さない
  takeRequestedPost("TH-1");
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("resolveThreadId", () => {
  // 記録にあるスレッドと書き込みのみを結ぶ（正常系）
  test.each([
    { id: "TH-1", expected: { threadId: "TH-1", postId: null } },
    { id: "TH-1-2", expected: { threadId: "TH-1", postId: "TH-1-2" } },
    { id: "TH-1-9", expected: null },
    { id: "TH-9", expected: null },
    { id: "D-1", expected: null },
    { id: "TH-1-2-3", expected: null },
  ])("resolve_thread_id $id", ({ id, expected }) => {
    // 実行・検証
    expect(resolveThreadId({ id, threads: lookup })).toEqual(expected);
  });
});

describe("threadLookupOf", () => {
  // タイトル・状態・書き込みの ID の並びを検索する（正常系）
  test.each([
    { id: "TH-1", expected: { title: "保存先", status: "open", posts: ["TH-1-1", "TH-1-2"] } },
    { id: "TH-2", expected: { title: "TH-2", status: "closed", posts: [] } },
    { id: "TH-9", expected: null },
  ])("thread_lookup_of $id", ({ id, expected }) => {
    // 実行・検証
    expect(lookup(id)).toEqual(expected);
  });
});

describe("takeRequestedPost", () => {
  // そのスレッドの書き込みのみを 1 回取り出す（正常系）
  test.each([
    { requested: "TH-1-2", expected: "TH-1-2" },
    { requested: "TH-10-1", expected: null },
    { requested: "TH-2-1", expected: null },
  ])("take_requested_post $requested", ({ requested, expected }) => {
    // 準備
    requestPost(requested);
    // 実行
    const first = takeRequestedPost("TH-1");
    const second = takeRequestedPost("TH-1");
    // 検証
    expect(first).toBe(expected);
    expect(second).toBeNull();
  });
});

describe("revealPost", () => {
  // 描かれている書き込みへ移動し、同じ書き込みの記録のみを削除する（正常系）
  test.each([
    { requested: "TH-1-1", remaining: null },
    { requested: "TH-1-2", remaining: "TH-1-2" },
  ])("reveal_post $requested", ({ requested, remaining }) => {
    // 準備
    const { post, scrollIntoView } = appendPost("TH-1-1");
    requestPost(requested);
    // 実行
    revealPost("TH-1-1");
    // 検証
    expect(scrollIntoView).toHaveBeenCalledExactlyOnceWith({ block: "nearest" });
    expect(post).toHaveFocus();
    expect(takeRequestedPost("TH-1")).toBe(remaining);
  });

  // 後から描かれた書き込みへ移動する（正常系）
  test("reveal_post_when_late", () => {
    // 準備
    const frames = holdFrames();
    revealPost("TH-1-1");
    const { post } = appendPost("TH-1-1");
    // 実行
    frames.release();
    // 検証
    expect(post).toHaveFocus();
  });

  // 上限の時間まで待ち、過ぎたら待つのを終える（正常系）
  test.each([
    { name: "before_limit", delay: waitLimitMs("post_reveal_sec") - 100, focused: true },
    { name: "after_limit", delay: waitLimitMs("post_reveal_sec") + 100, focused: false },
  ])("reveal_post_when_missing $name", ({ delay, focused }) => {
    // 準備
    vi.useFakeTimers();
    revealPost("TH-1-1");
    vi.advanceTimersByTime(delay);
    const { post } = appendPost("TH-1-1");
    // 実行
    vi.advanceTimersByTime(1000);
    // 検証
    expect(document.activeElement === post).toBe(focused);
    expect(vi.getTimerCount()).toBe(0);
  });

  // 描画が止まっている間に上限を過ぎても、再開した時点で要素があれば移動する（正常系）
  test("reveal_post_when_resumed", () => {
    // 準備
    const frames = holdFrames();
    const startedAt = performance.now();
    revealPost("TH-1-1");
    const { post } = appendPost("TH-1-1");
    vi.spyOn(performance, "now").mockReturnValue(startedAt + waitLimitMs("post_reveal_sec") * 2);
    // 実行
    frames.release();
    // 検証
    expect(post).toHaveFocus();
  });
});
