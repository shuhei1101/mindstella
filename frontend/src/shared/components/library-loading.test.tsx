import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { LibraryLoading } from "@/shared/components/library-loading";

const LOADING = "本文を読み込んでいます";
const SLOW = "本文の読み込みに時間がかかっています";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("LibraryLoading", () => {
  // 経過時間に応じて中身を替え、同じ要素を保つ（正常系）
  test("library_loading", () => {
    // 準備
    render(<LibraryLoading startedAt={performance.now()} />);
    const status = screen.getByRole("status");
    // 実行・検証
    for (const { step, expected } of [
      { step: 999, expected: "" },
      { step: 1, expected: LOADING },
      { step: 8999, expected: LOADING },
      { step: 1, expected: SLOW },
    ]) {
      act(() => { vi.advanceTimersByTime(step); });
      expect(screen.getByRole("status")).toBe(status);
      expect(status.textContent).toBe(expected);
    }
  });

  // 配置した時点の経過時間に応じた中身で描く（正常系）
  test.each([
    { name: "loading", elapsed: 2000, expected: LOADING },
    { name: "slow", elapsed: 11_000, expected: SLOW },
  ])("library_loading_when_started_earlier ($name)", ({ elapsed, expected }) => {
    // 実行
    render(<LibraryLoading startedAt={performance.now() - elapsed} />);
    // 検証
    expect(screen.getByRole("status").textContent).toBe(expected);
  });

  // 待つ間に起点を変えない（正常系）
  test("library_loading_when_started_at_changed", () => {
    // 準備
    const { rerender } = render(<LibraryLoading startedAt={performance.now() - 11_000} />);
    // 実行
    rerender(<LibraryLoading startedAt={performance.now()} />);
    // 検証
    expect(screen.getByRole("status").textContent).toBe(SLOW);
  });

  // 文言に対象の名前を入れる（正常系）
  test.each([
    { name: "loading", elapsed: 2000, expected: "ボードを読み込んでいます" },
    { name: "slow", elapsed: 11_000, expected: "ボードの読み込みに時間がかかっています" },
  ])("library_loading_when_target ($name)", ({ elapsed, expected }) => {
    // 実行
    render(<LibraryLoading startedAt={performance.now() - elapsed} target="ボード" />);
    // 検証
    expect(screen.getByRole("status").textContent).toBe(expected);
  });
});
