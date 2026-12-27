import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ThreadPost } from "@/features/comments/shared/thread-post";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

afterEach(() => {
  vi.restoreAllMocks();
});

/** 1 行 20px で 8 行の高さがある本文に見せる */
const stubLongText = (): void => {
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(8 * 20);
  const original = window.getComputedStyle.bind(window);
  vi.spyOn(window, "getComputedStyle").mockImplementation((element) => new Proxy(original(element), {
      get: (target, key) => {
        if (key === "lineHeight") return "20px";
        const value: unknown = Reflect.get(target, key);
        return typeof value === "function" ? (value as (...args: unknown[]) => unknown).bind(target) : value;
      },
    }));
};

const LONG_TEXT = ["1 行目", "2 行目", "3 行目", "4 行目", "5 行目", "6 行目", "7 行目", "8 行目"].join("\n\n");

describe("ThreadPost", () => {
  // AI の書き込み（正常系）
  test("thread_post", async () => {
    // 準備と実行
    render(<ThreadPost post={{ id: "TH-1-1", author: "ai", body: "どちらにしますか", created: "2026-11-01T00:00:00+00:00", seen: true }} />);
    // 検証
    const article = await screen.findByRole("article");
    expect(article).toHaveAttribute("data-author", "ai");
    expect(article).toHaveTextContent("どちらにしますか");
  });

  // 向け先の名前を、使用する側が指定する（正常系）
  test("thread_post_when_target_name", () => {
    // 準備と実行
    render(<ThreadPost pending={{ id: "C-1", target: "claude-md:/a/x.md", loc: null, thread: null, body: "本文", created: "2026-11-01T00:00:00+00:00" }} nameOf={() => "rules.md"} />);
    // 検証
    expect(screen.getByRole("button", { name: "rules.md へのコメントを修正" })).toBeInTheDocument();
  });

  // 書き換え（正常系）
  test("thread_post_when_pending_editing", () => {
    // 準備と実行
    render(
      <ThreadPost
        pending={{ id: "C-1", target: null, loc: null, thread: "TH-1", body: "返信", created: "2026-11-01T00:00:00+00:00" }}
        editing
        editBody="返信"
        onEditSubmit={vi.fn()}
        onEditCancel={vi.fn()}
      />,
    );
    // 検証
    expect(screen.getByRole("textbox")).toHaveValue("返信");
    expect(screen.getByRole("button", { name: "キャンセル" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "修正" })).toBeInTheDocument();
  });

  // 最新以外の長い書き込みを畳む（正常系）
  test.each([
    { fold: true, expected: true },
    { fold: false, expected: false },
  ])("thread_post_when_fold (fold: $fold)", async ({ fold, expected }) => {
    // 準備
    stubLongText();
    // 実行
    render(<ThreadPost post={{ id: "TH-1-1", author: "ai", body: LONG_TEXT, created: "2026-11-01T00:00:00+00:00", seen: true }} fold={fold} />);
    await screen.findByRole("article");
    // 検証
    const button = screen.queryByRole("button", { name: /TH-1-1 の書き込みの続きを表示/ });
    if (expected) {
      expect(await screen.findByRole("button", { name: /TH-1-1 の書き込みの続きを表示/ })).toHaveAttribute("aria-expanded", "false");
    } else {
      expect(button).toBeNull();
    }
  });

  // 記録の種類ごとの文言を出す（正常系）
  test.each([
    { kind: "closed" as const, author: "user" as const, reason: null, expected: "あなたがクローズにしました" },
    { kind: "reopened" as const, author: "ai" as const, reason: null, expected: "AI がオープンに戻しました" },
    { kind: "keep" as const, author: "user" as const, reason: null, expected: "あなたが保持しました" },
    { kind: "keep" as const, author: "ai" as const, reason: "後で参照する一覧", expected: "AI が保持しました" },
  ])("thread_post_when_event ($kind, $author)", async ({ kind, author, reason, expected }) => {
    // 準備と実行
    render(<ThreadPost event={{ kind, author, reason, created: "2026-11-01T00:00:00+00:00" }} />);
    // 検証
    const article = await screen.findByRole("article");
    expect(article).toHaveTextContent(expected);
    await waitFor(() => {
      expect(article.querySelector('[data-part="reason"]')?.textContent ?? null).toBe(reason);
    });
  });

  // 記録の長い理由を畳み、押すと開く（正常系）
  test.each([
    { kind: "closed" as const, label: "クローズにした理由" },
    { kind: "reopened" as const, label: "オープンに戻した理由" },
    { kind: "keep" as const, label: "保持した理由" },
  ])("thread_post_when_event_long_reason ($kind)", async ({ kind, label }) => {
    // 準備
    stubLongText();
    render(<ThreadPost event={{ kind, author: "ai", reason: LONG_TEXT, created: "2026-11-01T00:00:00+00:00" }} />);
    const more = await screen.findByRole("button", { name: new RegExp(`${label}の続きを表示`) });
    const before = more.getAttribute("aria-expanded");
    // 実行
    await userEvent.click(more);
    // 検証
    expect(before).toBe("false");
    expect(screen.getByRole("button", { name: new RegExp(label) })).toHaveAttribute("aria-expanded", "true");
  });
});
