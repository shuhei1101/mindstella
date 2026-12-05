import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { DetailSupplements } from "@/features/detail/detail-panel/components/detail-supplements";
import type { DetailTab } from "@/shared/stores/prefs-store";

describe("DetailSupplements", () => {
  // 選んだタブの中身だけを描画する（正常系）
  test.each<{ tab: DetailTab; shown: string; hidden: string[] }>([
    { tab: "main", shown: "本文の中身", hidden: ["関連の中身", "コメントの中身"] },
    { tab: "related", shown: "関連の中身", hidden: ["本文の中身", "コメントの中身"] },
    { tab: "comments", shown: "コメントの中身", hidden: ["本文の中身", "関連の中身"] },
  ])("detail_supplements: $tab", ({ tab, shown, hidden }) => {
    // 実行
    render(<DetailSupplements tab={tab} main={<p>本文の中身</p>} supplements={<p>関連の中身</p>} comments={<p>コメントの中身</p>} />);
    // 検証
    expect(screen.getByText(shown)).toBeInTheDocument();
    for (const text of hidden) expect(screen.queryByText(text)).not.toBeInTheDocument();
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
  });

  // 配る書き出しでコメントを選んでいるときは本文を描画する（正常系）
  test("detail_supplements_when_no_comments", () => {
    // 実行
    render(<DetailSupplements tab="comments" main={<p>本文の中身</p>} supplements={<p>関連の中身</p>} comments={null} />);
    // 検証
    expect(screen.getByText("本文の中身")).toBeInTheDocument();
    expect(screen.queryByText("関連の中身")).not.toBeInTheDocument();
  });
});
