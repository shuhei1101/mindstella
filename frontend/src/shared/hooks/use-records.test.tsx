import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";

import { useRecords } from "@/shared/hooks/use-records";
import { renderPreviewHook } from "@/testing/render";
import { setWaitLimits, waitLimitMs } from "@/shared/core/wait-limits";
import { stubRecords } from "@/testing/msw/fixtures";

describe("useRecords", () => {
  afterEach(() => { setWaitLimits(undefined); });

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

  // 記録の待ちの上限を画面に設定する（正常系）
  test.each([
    { name: "given", timeouts: { library_sec: 90 }, expected: 90_000 },
    { name: "missing", timeouts: undefined, expected: 30_000 },
  ])("use_records_when_timeouts ($name)", async ({ timeouts, expected }) => {
    // 準備
    stubRecords({ timeouts });
    // 実行
    const { result } = await renderPreviewHook({ path: "/?tab=decisions", useHook: () => useRecords() });
    await waitFor(() => { expect(result.current.index).not.toBeNull(); });
    // 検証
    expect(waitLimitMs("library_sec")).toBe(expected);
  });
});
