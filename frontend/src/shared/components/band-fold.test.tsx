import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { BandFold } from "@/shared/components/band-fold";

/** 要素の全文と見えている高さを差し替える */
const stubHeights = ({ scrollHeight, clientHeight }: { scrollHeight: number; clientHeight: number }): void => {
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(scrollHeight);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(clientHeight);
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("BandFold", () => {
  // 収まらないときだけ開閉のボタンを出し、押すと全文を開く（正常系）
  test.each([60, 20])("band_fold (scrollHeight: %s)", async (scrollHeight) => {
    // 準備
    vi.stubGlobal("ResizeObserver", class { observe(): void {} disconnect(): void {} });
    stubHeights({ scrollHeight, clientHeight: 20 });
    // 実行
    render(<BandFold>通知の本文</BandFold>);
    // 検証
    const text = screen.getByText("通知の本文");
    if (scrollHeight === 20) {
      expect(screen.queryByRole("button", { name: "通知の全文を表示" })).toBeNull();
      return;
    }
    const expand = screen.getByRole("button", { name: "通知の全文を表示" });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    expect(expand).toHaveAttribute("aria-controls", text.id);
    expect(text).not.toHaveAttribute("data-open");
    // 実行: 開く
    await userEvent.click(expand);
    // 検証
    const collapse = screen.getByRole("button", { name: "通知を折りたたむ" });
    expect(collapse).toHaveAttribute("aria-expanded", "true");
    expect(text).toHaveAttribute("data-open");
    // 実行: 閉じる
    await userEvent.click(collapse);
    // 検証
    expect(screen.getByRole("button", { name: "通知の全文を表示" })).toHaveAttribute("aria-expanded", "false");
    expect(text).not.toHaveAttribute("data-open");
  });

  // 役割を本文の要素に付ける（正常系）
  test.each(["status", undefined] as const)("band_fold_when_role (%s)", (role) => {
    // 実行
    render(<BandFold {...(role === undefined ? {} : { role })}>通知の本文</BandFold>);
    // 検証
    const text = screen.getByText("通知の本文");
    if (role === "status") expect(text).toHaveAttribute("role", "status");
    else expect(text).not.toHaveAttribute("role");
  });
});
