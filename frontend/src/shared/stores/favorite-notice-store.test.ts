import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";

import { clearFavoriteNotice, showFavoriteFailure, useFavoriteNotice } from "@/shared/stores/favorite-notice-store";

afterEach(() => {
  act(() => {
    clearFavoriteNotice();
  });
});

describe("showFavoriteFailure", () => {
  // 文と日時を記録する（正常系）
  test("show_favorite_failure", () => {
    // 準備
    const { result } = renderHook(() => useFavoriteNotice());
    // 実行
    act(() => {
      showFavoriteFailure("書き込めません");
    });
    // 検証
    expect(result.current?.text).toBe("お気に入りを変更できませんでした。書き込めません");
    expect(typeof result.current?.at).toBe("number");
  });
});
