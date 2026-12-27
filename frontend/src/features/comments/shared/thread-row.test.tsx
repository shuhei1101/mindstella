import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ThreadRow } from "@/features/comments/shared/thread-row";
import type { Thread } from "@/shared/core/comments";
import { targetLabel } from "@/shared/core/edits";
import { sampleRecordLookup } from "@/testing/record-lookup";

const thread = ({ seen, summary = "案の選び方" }: { seen: boolean; summary?: string }): Thread => ({
  id: "TH-1",
  status: "open",
  summary,
  tags: [],
  target: null,
  loc: null,
  events: [],
  keep: null,
  posts: [{ id: "TH-1-1", author: "ai", body: "どちらにしますか", created: "2026-11-01T00:00:00+00:00", seen }],
});

const KEEP = { author: "ai", reason: "一覧として残す", created: "2026-11-02T00:00:00+00:00" } as const;

describe("ThreadRow", () => {
  // 開く（正常系）
  test("thread_row", async () => {
    // 準備
    const onOpen = vi.fn();
    render(<ThreadRow thread={thread({ seen: true })} lookup={sampleRecordLookup} nameOf={targetLabel} folderOf={() => null} onOpen={onOpen} onTag={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /案の選び方/ }));
    // 検証
    expect(onOpen).toHaveBeenCalledWith("TH-1");
  });

  // 未読（正常系）
  test("thread_row_when_unread", () => {
    // 準備と実行
    render(<ThreadRow thread={thread({ seen: false })} lookup={sampleRecordLookup} nameOf={targetLabel} folderOf={() => null} onOpen={vi.fn()} onTag={vi.fn()} />);
    // 検証
    expect(screen.getByText("未読")).toBeInTheDocument();
  });

  // 行の中の ID にツールチップを出さない（正常系）
  test("thread_row_without_id_tooltip", () => {
    // 準備
    const { container } = render(<ThreadRow thread={thread({ seen: true, summary: "D-1 の案の選び方" })} lookup={sampleRecordLookup} nameOf={targetLabel} folderOf={() => null} onOpen={vi.fn()} onTag={vi.fn()} />);
    const button = screen.getByRole("button", { name: /案の選び方/ });
    const marker = container.querySelector<HTMLElement>('[data-record-id="D-1"]');
    // 実行
    act(() => {
      if (marker !== null) fireEvent.mouseEnter(marker);
      fireEvent.focus(button);
    });
    // 検証
    expect(document.querySelector('[role="tooltip"]')).toBeNull();
    expect(screen.getByRole("button", { name: /案の選び方/ })).toHaveAccessibleDescription(/保存先の決め方/);
  });

  // 保持中のスレッドにだけマーカーを出す（正常系）
  test.each([
    { name: "kept", props: { thread: { ...thread({ seen: true }), keep: KEEP } }, expected: true },
    { name: "not_kept", props: { thread: thread({ seen: true }) }, expected: false },
    { name: "pending", props: { pending: { id: "C-1", target: null, loc: null, thread: null, body: "新規", created: "2026-11-01T00:00:00+00:00" } }, expected: false },
  ])("thread_row_when_kept ($name)", ({ props, expected }) => {
    // 準備と実行
    render(<ThreadRow {...props} hasPendingReply={expected} lookup={sampleRecordLookup} nameOf={targetLabel} folderOf={() => null} onOpen={vi.fn()} onTag={vi.fn()} />);
    // 検証
    const parts = [...document.querySelectorAll('time, [data-part="keep"], [data-part="pending"]')].map((part) => part.getAttribute("data-part") ?? "time");
    expect(parts).toEqual(expected ? ["time", "keep", "pending"] : ["time"]);
    expect(screen.queryByText("保持中") !== null).toBe(expected);
  });

  // 未読の行の読み上げの名前に保持中を含める（正常系）
  test("thread_row_when_kept_unread", () => {
    // 準備と実行
    render(<ThreadRow thread={{ ...thread({ seen: false }), keep: KEEP }} hasPendingReply lookup={sampleRecordLookup} nameOf={targetLabel} folderOf={() => null} onOpen={vi.fn()} onTag={vi.fn()} />);
    // 検証
    expect(screen.getByRole("button", { name: /09:00、保持中、レビュー中の返信あり$/ })).toBeInTheDocument();
  });

  // CLAUDE.md へ向けたスレッドの向けた先は、ファイル名と直上のフォルダ名にする（正常系）
  test.each([
    { target: "claude-md:/a/b/CLAUDE.md", file: "CLAUDE.md", folder: "b", expected: "CLAUDE.md b" },
    { target: "local-rule", file: "CLAUDE.local.md", folder: null, expected: "CLAUDE.local.md" },
  ])("thread_row_when_claude_md ($target)", ({ target, file, folder, expected }) => {
    // 準備と実行
    render(<ThreadRow thread={{ ...thread({ seen: false }), target }} lookup={sampleRecordLookup} nameOf={() => file} folderOf={() => folder} onOpen={vi.fn()} onTag={vi.fn()} />);
    // 検証
    expect(screen.getByText(expected)).toBeInTheDocument();
    expect(screen.queryByText(target)).toBeNull();
    expect(screen.getByRole("button", { name: new RegExp(expected) })).toBeInTheDocument();
  });
});
