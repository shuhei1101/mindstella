import { describe, expect, test, vi } from "vitest";

import { RelatedList } from "@/features/detail/detail-panel/components/related-list";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { sampleRecordLookup } from "@/testing/record-lookup";
import { renderInPreviewRouter } from "@/testing/render";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

// 200 文字のタイトル
const LONG_TITLE = "長".repeat(200);

const dataWith = (title: string): MindmapData =>
  ({ decisions: [{ id: "D-1", title, status: "未決定" }], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] }, settings: {}, bodies: {} }) as unknown as MindmapData;

describe("RelatedList", () => {
  // 行のタイトルに全文の title を付け、空のタイトルには付けない（正常系）
  test.each([
    { name: "long_title", title: LONG_TITLE, expected: LONG_TITLE },
    { name: "empty_title", title: "", expected: null },
  ])("related_list_when_long_title ($name)", async ({ title, expected }) => {
    // 準備
    const index = buildIndex(dataWith(title));
    // 実行
    const { container } = await renderInPreviewRouter({ path: "/", ui: <RelatedList label="前提" ids={["D-1"]} index={index} lookup={sampleRecordLookup} onOpen={vi.fn()} /> });
    // 検証
    const meta = container.querySelector("li > span");
    expect(meta?.getAttribute("title") ?? null).toBe(expected);
  });
});
