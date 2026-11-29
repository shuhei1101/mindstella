import { afterEach, describe, expect, test } from "vitest";

import { usePanelFrontStore } from "@/shared/stores/panel-front-store";

afterEach(() => {
  usePanelFrontStore.setState({ front: "left" });
});

describe("usePanelFrontStore", () => {
  // 最後に呼んだ側が前になる（正常系）
  test("bring_to_front", () => {
    // 準備
    const { bringToFront } = usePanelFrontStore.getState();
    // 実行
    bringToFront("detail");
    const afterDetail = usePanelFrontStore.getState().front;
    bringToFront("left");
    // 検証
    expect(afterDetail).toBe("detail");
    expect(usePanelFrontStore.getState().front).toBe("left");
  });
});
