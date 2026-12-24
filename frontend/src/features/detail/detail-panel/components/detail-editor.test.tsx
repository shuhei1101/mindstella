import { render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { DetailEditor } from "@/features/detail/detail-panel/components/detail-editor";
import { NEW_ID_PREFIX, type PendingMarkKind } from "@/shared/core/edits";

describe("DetailEditor", () => {
  // タイトルのみに必須のマーカーを付け、読み上げの名前を変えない（正常系）
  test.each<{ name: string; id: string; marks: Record<string, PendingMarkKind> }>([
    { name: "edit", id: "T-1", marks: {} },
    { name: "add", id: `${NEW_ID_PREFIX}1`, marks: {} },
    { name: "marked", id: "T-1", marks: { title: "pending" } },
  ])("detail_editor_when_required ($name)", ({ id, marks }) => {
    // 実行
    const { container } = render(
      <DetailEditor kind="tasks" item={{ id, title: "作業", status: "未着手", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" }} marks={marks} blocked={{}} removing={false} removePending={false} removedOptions={[]} referrers={[]} usedTags={[]} body="" onChange={vi.fn()} onRemove={vi.fn()} onCancelRemove={vi.fn()} />,
    );
    // 検証
    const input = screen.getByRole("textbox", { name: "タイトル" });
    const label = container.querySelector(`label[for="${input.id}"]`);
    const asterisks = [...container.querySelectorAll('label [aria-hidden="true"]')].filter((element) => element.textContent.trim() === "*");
    expect(input).toBeRequired();
    expect(asterisks).toHaveLength(1);
    expect(label).toContainElement(asterisks[0] as HTMLElement);
    expect(screen.queryByText("必須")).toBeNull();
    const mark = container.querySelector('[data-kind="pending"]');
    if (marks["title"] === undefined) expect(mark).toBeNull();
    else expect(label?.compareDocumentPosition(mark as Element)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });
});
