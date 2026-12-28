import { afterEach, describe, expect, test, vi } from "vitest";

import { describeWaitLimit, onWaitLimitsChange, setWaitLimits, waitLimitMs } from "@/shared/core/wait-limits";

afterEach(() => { setWaitLimits(undefined); });

describe("setWaitLimits", () => {
  // 受けた値に置き換え、変わった場合だけ知らせる（正常系）
  test("set_wait_limits", () => {
    // 準備
    const listener = vi.fn();
    const stop = onWaitLimitsChange(listener);
    // 実行
    const seen = [{ library_sec: 90 }, { library_sec: 90 }, undefined].map((timeouts) => {
      setWaitLimits(timeouts);
      return waitLimitMs("library_sec");
    });
    stop();
    setWaitLimits({ library_sec: 90 });
    // 検証
    expect(seen).toEqual([90_000, 90_000, 30_000]);
    expect(listener).toHaveBeenCalledTimes(2);
  });
});

describe("describeWaitLimit", () => {
  // 上限の秒数と設定のキーを含める（正常系）
  test("describe_wait_limit", () => {
    // 実行
    const text = describeWaitLimit("library_sec");
    // 検証
    expect(text).toBe("30 秒（設定のキー: preview.library.timeout_sec）");
  });
});
