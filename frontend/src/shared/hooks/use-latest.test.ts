import { renderHook } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { useLatest } from "@/shared/hooks/use-latest";

describe("useLatest", () => {
  // 同じ ref が最後の値を持つ（正常系）
  test("use_latest", () => {
    // 準備
    const { result, rerender } = renderHook(({ value }) => useLatest(value), { initialProps: { value: "前" } });
    const before = result.current;
    // 実行
    rerender({ value: "後" });
    // 検証
    expect(result.current).toBe(before);
    expect(result.current.current).toBe("後");
  });
});
