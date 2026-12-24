import { afterEach, describe, expect, test } from "vitest";

import { useRightEntryStore } from "@/shared/stores/right-entry-store";

afterEach(() => {
  useRightEntryStore.setState({ entry: { within: false } });
});

describe("useRightEntryStore", () => {
  // 開くたびに別の値になる（正常系）
  test("enter", () => {
    // 準備
    const { enter } = useRightEntryStore.getState();
    // 実行
    enter(false);
    const first = useRightEntryStore.getState().entry;
    enter(false);
    const second = useRightEntryStore.getState().entry;
    enter(true);
    const third = useRightEntryStore.getState().entry;
    // 検証
    expect([first.within, second.within, third.within]).toEqual([false, false, true]);
    expect(second).not.toBe(first);
  });
});
