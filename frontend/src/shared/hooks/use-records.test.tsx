import { waitFor } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { useRecords } from "@/shared/hooks/use-records";
import { renderPreviewHook } from "@/testing/render";

describe("useRecords", () => {
  // 呼び出し元が別でも、同じ記録と編集から作った索引は同じものを返却する（正常系）
  test("use_records_when_called_twice", async () => {
    // 準備・実行
    const { result } = await renderPreviewHook({ path: "/?tab=decisions", useHook: () => [useRecords(), useRecords()] as const });
    // 検証
    await waitFor(() => { expect(result.current[0].index).not.toBeNull(); });
    const [first, second] = result.current;
    expect(second.index).toBe(first.index);
    expect(second.rawIndex).toBe(first.rawIndex);
  });
});
