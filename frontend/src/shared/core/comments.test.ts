import { describe, expect, test } from "vitest";

import {
  choiceOf,
  commentNumber,
  hasUnseen,
  isBlockedReply,
  mdmarkCommentsOf,
  pendingCommentCounts,
  pendingThreads,
  reviewLabel,
  threadCounts,
  threadTimeline,
  threadTitle,
  visibleThreads,
  withSeen,
  type ReviewItem,
  type Thread,
} from "@/shared/core/comments";

const post = (patch: Partial<Thread["posts"][number]> = {}): Thread["posts"][number] => ({ id: "TH-1-1", author: "ai", created: "2026-11-01T00:00:00+00:00", body: "最初の行\n二行目", seen: true, ...patch });
const thread = (patch: Partial<Thread> = {}): Thread => ({ id: "TH-1", status: "open", summary: "", tags: [], target: null, loc: null, posts: [post()], events: [], keep: null, ...patch });
const item = (patch: Partial<ReviewItem> = {}): ReviewItem => ({ id: "C-1", target: "D-1", loc: null, thread: null, body: "本文", created: "2026-11-01T00:00:00+00:00", ...patch });

describe("commentNumber", () => {
  // 番号を返却する（正常系）
  test("comment_number", () => {
    expect(commentNumber("C-12")).toBe(12);
  });
});

describe("threadTitle", () => {
  // 要約が無い（正常系）
  test("thread_title_when_no_summary", () => {
    expect(threadTitle(thread({ summary: "" }))).toBe("最初の行");
  });
});

describe("visibleThreads", () => {
  // 状態とタグで絞る（正常系）
  test("visible_threads", () => {
    // 準備
    const threads = [
      thread({ id: "TH-1", tags: ["画面"] }),
      thread({ id: "TH-2" }),
      thread({ id: "TH-3", status: "closed", tags: ["画面"] }),
    ];
    // 実行
    const result = visibleThreads({ threads, filter: "open", tag: "画面" });
    // 検証
    expect(result.map((entry) => entry.id)).toEqual(["TH-1"]);
  });
});

describe("threadCounts", () => {
  // 件数を数える（正常系）
  test("thread_counts", () => {
    // 準備
    const threads = [thread({ id: "TH-1" }), thread({ id: "TH-2" }), thread({ id: "TH-3", status: "closed" })];
    // 実行と検証
    expect(threadCounts({ threads, tag: null })).toEqual({ open: 2, closed: 1, all: 3 });
  });
});

describe("pendingThreads", () => {
  // タグで絞っている（正常系）
  test("pending_threads_when_tagged", () => {
    expect(pendingThreads({ items: [item()], filter: "open", tag: "画面" })).toEqual([]);
  });
});

describe("isBlockedReply", () => {
  // クローズのスレッド（正常系）
  test("is_blocked_reply", () => {
    expect(isBlockedReply({ item: item({ target: null, thread: "TH-1" }), threads: [thread({ status: "closed" })] })).toBe(true);
  });
});

describe("threadTimeline", () => {
  // 日時の順（正常系）
  test("thread_timeline", () => {
    // 準備
    const target = thread({
      posts: [post({ id: "TH-1-1", created: "2026-11-01T00:00:00+00:00" }), post({ id: "TH-1-2", created: "2026-11-03T00:00:00+00:00" })],
      events: [{ kind: "closed", author: "user", created: "2026-11-02T00:00:00+00:00", reason: null }],
    });
    // 実行
    const result = threadTimeline(target);
    // 検証
    expect(result.map((entry) => ("post" in entry ? entry.post.id : "event"))).toEqual(["TH-1-1", "event", "TH-1-2"]);
  });
});

describe("reviewLabel", () => {
  // 項目を指さない（正常系）
  test("review_label_when_no_target", () => {
    expect(reviewLabel(item({ target: null, thread: null }))).toBe("項目を指さないコメント");
  });

  // 案の選択（正常系）
  test("review_label_when_choice", () => {
    expect(reviewLabel(item({ target: "D-1", choice: { key: "B" } }))).toBe("D-1 への案の選択");
  });

  // 向けた先と返信の名前（正常系）
  test.each([
    { name: "local_rule", patch: { target: "local-rule" }, expected: "CLAUDE.local.md へのコメント" },
    { name: "workspace_rule", patch: { target: "workspace-rule" }, expected: "CLAUDE.md へのコメント" },
    { name: "item", patch: { target: "D-1" }, expected: "D-1 へのコメント" },
    { name: "reply", patch: { target: "workspace-rule", thread: "TH-1" }, expected: "TH-1 への返信" },
  ])("review_label_when_target ($name)", ({ patch, expected }) => {
    // 実行と検証
    expect(reviewLabel(item(patch))).toBe(expected);
  });
});

describe("hasUnseen", () => {
  // 未読の書き込み（正常系）
  test("has_unseen", () => {
    expect(hasUnseen(thread({ posts: [post(), post({ id: "TH-1-2", seen: false })] }))).toBe(true);
  });
});

describe("withSeen", () => {
  // 開いたスレッドだけ既読（正常系）
  test("with_seen", () => {
    // 準備
    const threads = [thread({ id: "TH-1", posts: [post({ seen: false })] }), thread({ id: "TH-2", posts: [post({ id: "TH-2-1", seen: false })] })];
    // 実行
    const result = withSeen({ threads, id: "TH-1" });
    // 検証
    expect(result.map((entry) => entry.posts.every((one) => one.seen))).toEqual([true, false]);
  });
});

describe("choiceOf", () => {
  // その検討事項への案の選択だけを返却する（正常系）
  test("choice_of", () => {
    // 準備
    const items = [item({ id: "C-1" }), item({ id: "C-2", body: null, choice: { key: "B" } }), item({ id: "C-3", target: "D-2", body: null, choice: { key: "A" } })];
    // 実行・検証
    expect(choiceOf({ items, target: "D-1" })?.id).toBe("C-2");
    expect(choiceOf({ items, target: "D-9" })).toBeUndefined();
  });
});

describe("pendingCommentCounts", () => {
  // 新規スレッドと返信を向けた項目へ数え、案の選択を数えない（正常系）
  test("pending_comment_counts", () => {
    // 準備
    const threads = [thread({ id: "TH-1", target: "D-1" }), thread({ id: "TH-2", target: "D-2" }), thread({ id: "TH-3", target: null })];
    const pending = [
      item({ id: "C-1", target: "D-1" }),
      item({ id: "C-2", target: null, thread: "TH-1" }),
      item({ id: "C-3", target: null, thread: "TH-1" }),
      item({ id: "C-4", target: null, thread: "TH-2" }),
      item({ id: "C-5", target: null, thread: "TH-3" }),
      item({ id: "C-6", target: null, thread: "TH-9" }),
      item({ id: "C-7", target: "D-1", choice: { key: "A" } }),
    ];
    // 実行
    const result = pendingCommentCounts({ pending, threads });
    // 検証
    expect(result).toEqual({ "D-1": 3, "D-2": 1 });
  });
});

describe("mdmarkCommentsOf", () => {
  /** D-1 の本文への C-1・D-1 の title への C-2・D-2 の本文への C-3 と、D-1 の本文への TH-1 */
  const bodyLoc = { kind: "body" as const, quote: "言い換えたい文", prefix: "前の文。", suffix: "後ろの文。" };
  const items = [
    item({ id: "C-1", target: "D-1", loc: bodyLoc, body: "ここを言い換える" }),
    item({ id: "C-2", target: "D-1", loc: { kind: "value", key: "title", quote: "題", prefix: "", suffix: "" }, body: "題を変える" }),
    item({ id: "C-3", target: "D-2", loc: bodyLoc, body: "別の項目" }),
  ];
  const threads = [thread({ id: "TH-1", target: "D-1", loc: bodyLoc, posts: [post({ id: "TH-1-1", body: "最初の書き込み" }), post({ id: "TH-1-2", body: "返信" })] })];

  // その箇所のコメントだけを並べる（正常系）
  test("mdmark_comments_of", () => {
    // 実行
    const result = mdmarkCommentsOf({ id: "D-1", key: null, items, threads });
    // 検証
    expect(result).toEqual([
      { id: "C-1", quote: "言い換えたい文", prefix: "前の文。", suffix: "後ろの文。", body: "ここを言い換える" },
      { id: "TH-1", quote: "言い換えたい文", prefix: "前の文。", suffix: "後ろの文。", body: "最初の書き込み" },
    ]);
  });

  // 値のキーで絞る（正常系）
  test("mdmark_comments_of_when_value", () => {
    // 実行
    const result = mdmarkCommentsOf({ id: "D-1", key: "title", items, threads });
    // 検証
    expect(result.map((comment) => comment.id)).toEqual(["C-2"]);
  });
});
