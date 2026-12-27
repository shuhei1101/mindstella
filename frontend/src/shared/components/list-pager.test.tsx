import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ListPager } from "@/shared/components/list-pager";
import { TestProviders } from "@/testing/test-providers";

afterEach(() => {
  vi.unstubAllGlobals();
});

/** 件数の読み上げの要素と同じ名前のボタン */
const button = (name: string): HTMLElement => screen.getByRole("button", { name });

describe("ListPager", () => {
  // 番号と前後のボタンで切り替える（正常系）
  test.each([
    { name: "次のページ", calls: [[3]] },
    { name: "前のページ", calls: [[1]] },
    { name: "5 ページ", calls: [[5]] },
    { name: "2 ページ", calls: [] },
  ])("list_pager ($name)", async ({ name, calls }) => {
    // 準備
    const onChange = vi.fn();
    render(<ListPager label="資料の一覧" total={240} page={2} onChange={onChange} />, { wrapper: TestProviders });
    // 実行
    await userEvent.click(button(name));
    // 検証
    expect(onChange.mock.calls).toEqual(calls);
    expect(screen.getByRole("status")).toHaveTextContent("240 件中 51〜100 件");
  });

  // 端のページのボタンは、押しても通知しない（正常系）
  test.each([
    { page: 1, name: "前のページ" },
    { page: 5, name: "次のページ" },
  ])("list_pager_when_edge ($name)", async ({ page, name }) => {
    // 準備
    const onChange = vi.fn();
    render(<ListPager label="資料の一覧" total={240} page={page} onChange={onChange} />, { wrapper: TestProviders });
    // 実行
    await userEvent.click(button(name));
    // 検証
    expect(button(name)).toHaveAttribute("aria-disabled", "true");
    expect(button(name)).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
  });

  // 変更のあるページにマーカーを出す（正常系）
  test("list_pager_when_changed", () => {
    // 実行
    render(<ListPager label="資料の一覧" total={1000} page={2} onChange={vi.fn()} changedPages={new Set([2, 11])} />, { wrapper: TestProviders });
    // 検証
    expect(button("2 ページ（変更あり）")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "4〜19 ページに変更あり" })).toBeInTheDocument();
  });

  // 1 ページに収まる一覧では何も描かない（正常系）
  test.each([0, 50])("list_pager_when_one_page (%i)", (total) => {
    // 実行
    render(<ListPager label="資料の一覧" total={total} page={1} onChange={vi.fn()} />, { wrapper: TestProviders });
    // 検証
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  // 小さい表示と狭い領域の表示（正常系）
  test.each([
    { name: "compact", visible: false },
    { name: "narrow", visible: true },
  ])("list_pager_when_compact ($name)", ({ name, visible }) => {
    // 準備
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: true, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn() }));
    // 実行
    render(<ListPager label="完了の列" total={1000} page={10} onChange={vi.fn()} {...{ [name]: true }} />, { wrapper: TestProviders });
    // 検証
    const pager = screen.getByRole("navigation", { name: "完了の列のページ" });
    expect(within(pager).getAllByRole("button").map((element) => element.textContent).filter((text) => text !== "")).toEqual(["1", "10", "20"]);
    expect(screen.getByRole("status").tagName === "P").toBe(visible);
  });
});
