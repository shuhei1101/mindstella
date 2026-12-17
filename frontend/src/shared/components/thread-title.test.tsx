import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ThreadTitle } from "@/shared/components/thread-title";
import type { LookupRecordId, RecordIdTarget } from "@/shared/core/record-ids";
import classes from "@/shared/components/thread-title.module.css";

/** 見本の記録にある ID と中身（D-99 は記録に無い） */
const TARGETS: Record<string, RecordIdTarget> = {
  "D-1": { id: "D-1", kind: "item", title: "保存先の決め方", kindLabel: "検討事項", status: "未決定" },
  "TH-1": { id: "TH-1", kind: "thread", title: "保存先の候補", kindLabel: "スレッド", status: "オープン" },
};

const lookup: LookupRecordId = (id) => TARGETS[id] ?? null;

describe("ThreadTitle", () => {
  // タイトルの中の記録にある ID をリンクにする（正常系）
  test("thread_title_id_links", () => {
    // 実行
    const { container } = render(<ThreadTitle title="D-1 の決め方（TH-1 の続き、D-99 は除く）" lookup={lookup} />);
    // 検証
    expect(container.querySelector('a[data-record-id="D-1"]')).not.toBeNull();
    expect(container.querySelector('a[data-record-id="TH-1"]')).not.toBeNull();
    expect(container.querySelector('[data-record-id="D-99"]')).toBeNull();
    expect(container).toHaveTextContent("D-1 の決め方（TH-1 の続き、D-99 は除く）");
  });

  // 全文を閉じている間は 1 行にして title を持つ（正常系）
  test("thread_title", () => {
    // 実行
    render(<ThreadTitle title="案の選び方を決めるスレッド" lookup={lookup} />);
    // 検証
    const title = screen.getByText("案の選び方を決めるスレッド").closest("[id]");
    expect(title).not.toHaveAttribute("data-open");
    expect(title).toHaveAttribute("title", "案の選び方を決めるスレッド");
  });
});

/** タイトルの要素の見えている幅を 200px、全文の幅を `width` にし、ResizeObserver を何もしない実装に差し替える */
const stubTitleWidth = (width: number): void => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe = (): void => undefined;
      disconnect = (): void => undefined;
    },
  );
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(200);
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(width);
};

const LONG_TITLE = "長文の書き込みで始めたスレッドのタイトル";

describe("ThreadTitle の 1 行の省略", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  // 1 行に収まらないときだけ開閉のボタンを出す（正常系）
  test.each([
    { width: 400, expected: true },
    { width: 200, expected: false },
  ])("thread_title_when_truncated（$width）", async ({ width, expected }) => {
    // 準備
    stubTitleWidth(width);
    // 実行
    const { container } = render(<ThreadTitle title={LONG_TITLE} lookup={lookup} />);
    // 検証
    const part = container.querySelector('[data-part="thread-title"]');
    if (expected) {
      const button = await screen.findByRole("button", { name: "タイトルの続きを表示" });
      const title = document.getElementById(button.getAttribute("aria-controls") ?? "");
      expect(part).toHaveAttribute("data-clamped");
      expect(button).toHaveAttribute("aria-expanded", "false");
      expect(title).toHaveTextContent(LONG_TITLE);
      // ボタンはタイトルの要素の後ろの行に並ぶ
      expect(part).toHaveClass(String(classes.title));
      expect(title?.nextElementSibling).toBe(button);
    } else {
      await new Promise((resolve) => requestAnimationFrame(resolve));
      expect(part).not.toHaveAttribute("data-clamped");
      expect(screen.queryByRole("button")).toBeNull();
    }
  });

  // 開閉のボタンで全文を開き、もう一度押すと 1 行に戻す（正常系）
  test("thread_title_when_toggled", async () => {
    // 準備
    stubTitleWidth(400);
    const { container } = render(<ThreadTitle title={LONG_TITLE} lookup={lookup} />);
    const part = container.querySelector('[data-part="thread-title"]');
    const title = screen.getByText(LONG_TITLE).closest("[id]");
    // 実行（開く）
    await userEvent.click(await screen.findByRole("button", { name: "タイトルの続きを表示" }));
    // 検証（開く）
    expect(part).not.toHaveAttribute("data-clamped");
    expect(title).not.toHaveAttribute("title");
    expect(screen.getByRole("region", { name: "スレッドのタイトルの全文" })).toBe(title);
    expect(screen.getByRole("button", { name: "タイトルを折りたたむ" })).toHaveAttribute("aria-expanded", "true");
    // 実行（折りたたむ）
    await userEvent.click(screen.getByRole("button", { name: "タイトルを折りたたむ" }));
    // 検証（折りたたむ）
    expect(part).toHaveAttribute("data-clamped");
    expect(title).toHaveAttribute("title", LONG_TITLE);
    expect(screen.queryByRole("region")).toBeNull();
  });
});
