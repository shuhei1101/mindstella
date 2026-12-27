import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { matchFilterCandidates, SearchDialog } from "@/features/search/search/search-dialog";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { sampleRecordLookup } from "@/testing/record-lookup";

const empty = { decisions: [], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] }, bodies: {} };
const index = buildIndex({
  ...empty,
  decisions: [
    { id: "D-1", title: "画面" },
    { id: "D-2", title: "画面の分け方" },
  ],
  tasks: [{ id: "T-1", title: "作業", body: "docs/T-1.md" }],
  bodies: { "docs/T-1.md": "画面を作る" },
} as unknown as MindmapData);

const props = (patch: Partial<Parameters<typeof SearchDialog>[0]> = {}) => ({ index, lookup: sampleRecordLookup, query: "", onQueryChange: vi.fn(), onOpen: vi.fn(), onClose: vi.fn(), ...patch });

/** scrollIntoView を呼ばれた要素と引数。jsdom は scrollIntoView を持たないため、呼び出しのみを受ける */
const scrolled = vi.fn<(call: { target: Element; options: unknown }) => void>();

beforeEach(() => {
  scrolled.mockClear();
  Element.prototype.scrollIntoView = function scrollIntoView(this: Element, options?: unknown) {
    scrolled({ target: this, options });
  };
});

describe("SearchDialog", () => {
  // 空のときの案内（正常系）
  test("search_dialog", () => {
    // 実行
    render(<SearchDialog {...props()} />);
    // 検証
    expect(screen.getByRole("status")).toHaveTextContent("ID・タイトル・本文で、すべての項目を検索します。");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    const input = screen.getByRole("combobox", { name: "検索キーワード" });
    expect(input).not.toHaveAttribute("aria-controls");
    expect(input).not.toHaveAttribute("aria-activedescendant");
  });

  // 変換中は検索の言葉を通知せず、入力欄の文字を query で上書きしない（正常系）
  test("search_dialog_when_composing", () => {
    // 準備
    const onQueryChange = vi.fn();
    const { rerender } = render(<SearchDialog {...props({ onQueryChange })} />);
    const input = screen.getByRole("combobox", { name: "検索キーワード" });
    // 実行（変換中の入力と、変換中の親の再描画）
    fireEvent.compositionStart(input);
    fireEvent.input(input, { target: { value: "ほ" }, isComposing: true });
    fireEvent.input(input, { target: { value: "ほぞ" }, isComposing: true });
    rerender(<SearchDialog {...props({ onQueryChange, query: "" })} />);
    // 検証
    expect(onQueryChange).not.toHaveBeenCalled();
    expect(input).toHaveValue("ほぞ");
    // 実行（確定）
    fireEvent.input(input, { target: { value: "保存先" }, isComposing: true });
    fireEvent.compositionEnd(input, { data: "保存先" });
    // 検証
    expect(onQueryChange.mock.calls).toEqual([["保存先"]]);
  });

  // 段階ごとの見出しで並べる（正常系）
  test("search_dialog_when_tiers", () => {
    // 実行
    render(<SearchDialog {...props({ query: "画面" })} />);
    // 検証
    const section = (name: string) => screen.getByRole("group", { name });
    expect(within(section("完全に一致")).getByText("D-1")).toBeInTheDocument();
    expect(within(section("タイトルに一致")).getByText("D-2")).toBeInTheDocument();
    expect(within(section("ほかの所に一致")).getByText("T-1")).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  // 矢印と Enter で開く（正常系）
  test("search_dialog_when_enter", async () => {
    // 準備
    const onOpen = vi.fn();
    render(<SearchDialog {...props({ query: "画面", onOpen })} />);
    // 実行
    await userEvent.keyboard("{ArrowDown}{Enter}");
    // 検証
    expect(onOpen).toHaveBeenCalledExactlyOnceWith("D-2");
  });

  // 入力欄の読み上げの役割（正常系）
  test.each([
    { query: "", expanded: "false" },
    { query: "無い言葉", expanded: "false" },
    { query: "画面", expanded: "true" },
  ])("search_dialog_when_combobox ($query)", ({ query, expanded }) => {
    // 実行
    render(<SearchDialog {...props({ query })} />);
    // 検証
    const input = screen.getByRole("combobox", { name: "検索キーワード" });
    expect(input).toHaveAttribute("aria-autocomplete", "list");
    expect(input).toHaveAttribute("aria-expanded", expanded);
  });

  // 矢印を押すたびに選択中の行を表示範囲に入れる（正常系）
  test.each([
    { keys: ["{ArrowUp}"], selected: "タグ = 画面" },
    { keys: ["{ArrowDown}"], selected: "D-1" },
    { keys: ["{ArrowDown}", "{ArrowDown}"], selected: "D-2" },
    { keys: ["{ArrowDown}", "{ArrowUp}"], selected: "タグ = 画面" },
    { keys: ["{ArrowDown}", "{ArrowDown}", "{ArrowDown}"], selected: "T-1" },
    { keys: ["{ArrowDown}", "{ArrowDown}", "{ArrowDown}", "{ArrowDown}"], selected: "T-1" },
  ])("search_dialog_when_arrow ($keys)", async ({ keys, selected }) => {
    // 準備
    const filterCandidates = [{ key: "tags", label: "タグ", value: "画面", count: 1 }];
    render(<SearchDialog {...props({ query: "画面", filterCandidates, onApplyFilter: vi.fn() })} />);
    // 実行
    await userEvent.keyboard(keys.join(""));
    // 検証
    const option = screen.getByRole("option", { selected: true });
    expect(option).toHaveTextContent(selected);
    expect(scrolled).toHaveBeenCalledTimes(keys.length);
    expect(scrolled).toHaveBeenLastCalledWith({ target: option, options: { block: "nearest" } });
    expect(scrolled.mock.calls.map(([call]) => call.options)).toEqual(keys.map(() => ({ block: "nearest" })));
  });

  // 候補も結果も無い場合の矢印（正常系）
  test("search_dialog_when_arrow_without_option", async () => {
    // 準備
    render(<SearchDialog {...props({ query: "無い言葉" })} />);
    // 実行
    await userEvent.keyboard("{ArrowDown}");
    // 検証
    expect(scrolled).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("該当する項目はありません。別の条件を試してください。");
  });

  // 検索の言葉を変えたら一覧を先頭に戻す（正常系）
  test.each([
    {
      operation: "input",
      change: (input: HTMLElement) => {
        fireEvent.input(input, { target: { value: "画面の" } });
      },
    },
    {
      operation: "composition",
      change: (input: HTMLElement) => {
        fireEvent.compositionStart(input);
        fireEvent.input(input, { target: { value: "画面の" }, isComposing: true });
        fireEvent.compositionEnd(input, { data: "の" });
      },
    },
  ])("search_dialog_when_query_changed ($operation)", async ({ change }) => {
    // 準備
    const onQueryChange = vi.fn();
    const { rerender } = render(<SearchDialog {...props({ query: "画面", onQueryChange })} />);
    await userEvent.keyboard("{ArrowDown}");
    screen.getByRole("listbox").scrollTop = 900;
    // 実行
    change(screen.getByRole("combobox", { name: "検索キーワード" }));
    rerender(<SearchDialog {...props({ query: "画面の", onQueryChange })} />);
    // 検証
    expect(onQueryChange).toHaveBeenCalledExactlyOnceWith("画面の");
    expect(screen.getByRole("listbox").scrollTop).toBe(0);
    expect(screen.getAllByRole("option")[0]).toHaveAttribute("aria-selected", "true");
  });

  // 操作の無い再描画ではスクロールしない（正常系）
  test("search_dialog_when_rerendered", () => {
    // 準備
    const { rerender } = render(<SearchDialog {...props({ query: "画面" })} />);
    screen.getByRole("listbox").scrollTop = 900;
    // 実行
    rerender(<SearchDialog {...props({ query: "画面" })} />);
    // 検証
    expect(scrolled).not.toHaveBeenCalled();
    expect(screen.getByRole("listbox").scrollTop).toBe(900);
  });

  // 該当しない（正常系）
  test("search_dialog_when_no_hit", () => {
    // 実行
    render(<SearchDialog {...props({ query: "無い言葉" })} />);
    // 検証
    expect(screen.getByRole("status")).toHaveTextContent("該当する項目はありません。別の条件を試してください。");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  // 開いている間の Ctrl+K で言葉を選び直す（正常系）
  test("search_dialog_when_shortcut", () => {
    // 準備
    render(<SearchDialog {...props({ query: "画面" })} />);
    const input = screen.getByRole<HTMLInputElement>("combobox", { name: "検索キーワード" });
    input.setSelectionRange(input.value.length, input.value.length);
    // 実行
    const event = new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true, cancelable: true });
    fireEvent(input, event);
    // 検証
    expect(input.selectionStart).toBe(0);
    expect(input.selectionEnd).toBe(input.value.length);
    expect(event.defaultPrevented).toBe(true);
  });
  // 候補を先頭に並べて選ぶ（正常系）
  test("search_dialog_when_filter_candidate", async () => {
    // 準備
    const onApplyFilter = vi.fn();
    const filterCandidates = [
      { key: "tags", label: "タグ", value: "廃止", count: 1 },
      { key: "tags", label: "タグ", value: "画面", count: 2 },
    ];
    render(<SearchDialog {...props({ query: "廃" })} filterCandidates={filterCandidates} onApplyFilter={onApplyFilter} />);
    // 実行
    await userEvent.keyboard("{Enter}");
    // 検証
    const group = screen.getByRole("group", { name: "絞り込みをオンにする" });
    expect(within(group).getAllByRole("option").map((option) => option.textContent)).toEqual([expect.stringContaining("タグ = 廃止")]);
    expect(onApplyFilter).toHaveBeenCalledExactlyOnceWith({ key: "tags", value: "廃止" });
  });
});

describe("matchFilterCandidates", () => {
  // 前方一致と表記の揺れ（正常系）
  test.each([
    { query: "ｕｉ", expected: ["UI"] },
    { query: "画", expected: ["画面"] },
    { query: " ", expected: [] },
  ])("match_filter_candidates", ({ query, expected }) => {
    // 準備
    const candidates = ["UI", "画面", "旧画面"].map((value) => ({ key: "tags", label: "タグ", value, count: 1 }));
    // 実行
    const matched = matchFilterCandidates({ candidates, query });
    // 検証
    expect(matched.map(({ value }) => value)).toEqual(expected);
  });
});

describe("SearchDialog tooltip", () => {
  // 閉じるボタンのツールチップ（正常系）
  test("search_dialog_when_close_title", () => {
    // 実行
    render(<SearchDialog {...props()} />);
    // 検証
    expect(screen.getByRole("button", { name: "検索を閉じる" })).toHaveAttribute("data-tooltip", "閉じる（Esc）");
    expect(screen.getByRole("button", { name: "検索を閉じる" })).toHaveAttribute("aria-keyshortcuts", "Escape");
  });
});
