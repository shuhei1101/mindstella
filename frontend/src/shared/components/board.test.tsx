import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { MdmarkViewBoardColumn, MdmarkViewItem } from "@/shared/adapters/mdmark-elements";
import { Board, ItemCard } from "@/shared/components/board";
import { buildIndex, type Item, type MindmapData } from "@/shared/core/records";
import { useListOrderStore } from "@/shared/stores/list-order-store";
import { RECORDS } from "@/testing/msw/handlers";
import { completeLibrary, failLibraries, getLibrary, holdLibraries, releaseLibraries } from "@/testing/libraries";
import { sampleRecordLookup } from "@/testing/record-lookup";
import { TestProviders } from "@/testing/test-providers";

// 読み込みの結果（テストごとに書き換える。null のときは、描画のライブラリの差し替えの状態に従う）
const libraryStatus = vi.hoisted((): { current: "ready" | "failed" | null } => ({ current: "ready" }));
vi.mock("@/shared/adapters/libraries", async (original) => {
  const fake = await import("@/testing/libraries");
  return { ...(await original<object>()), ...fake, useLibrary: (name: "mdmark") => (libraryStatus.current === null ? fake.useLibrary(name) : { status: libraryStatus.current, library: null }) };
});

/** 状態と更新日時を持つ項目を作る */
const item = ({ id, status, updated = "2026-11-01T00:00:00+00:00" }: { id: string; status: string; updated?: string }): Item => ({ id, title: `${id}の題`, status, created: "2026-11-01T00:00:00+00:00", updated });

/** 描いた `<mdmark-view>` */
const viewElement = (): HTMLElement & { order: string[]; items: MdmarkViewItem[]; columnEmptyText: Record<string, string>; boardColumns: Record<string, MdmarkViewBoardColumn> | undefined; fill: boolean } => {
  const view = document.querySelector<HTMLElement>("mdmark-view");
  if (view === null) throw new Error("mdmark-view が無い");
  return view as HTMLElement & { order: string[]; items: MdmarkViewItem[]; columnEmptyText: Record<string, string>; boardColumns: Record<string, MdmarkViewBoardColumn> | undefined; fill: boolean };
};

/** `<mdmark-view>` から項目の押下を送信する */
const clickItem = (key: string): void => {
  viewElement().dispatchEvent(new CustomEvent("mdmark-item-click", { detail: { key } }));
};

describe("Board", () => {
  // 状態ごとの列に並べる（正常系）
  test("board", () => {
    // 準備
    libraryStatus.current = "ready";
    const statuses = ["todo", "doing", "done"];
    // 実行
    render(<Board columns={statuses.map((status) => ({ status, items: [item({ id: "T-1", status: "todo" }), item({ id: "T-2", status: "doing" })].filter((entry) => entry.status === status), excluded: false }))} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" onOpen={vi.fn()} onOpenAdded={vi.fn()} />);
    // 検証
    const view = viewElement();
    expect(view.order).toEqual(statuses);
    expect(view.items.map((entry) => [entry.key, entry.values["状態"]])).toEqual([
      ["T-1", "todo"],
      ["T-2", "doing"],
    ]);
    expect(view.columnEmptyText["done"]).toBe("項目はありません。");
    expect(view.fill).toBe(true);
  });

  // 項目の押下でその項目を開く（正常系）
  test("board_when_item_click", () => {
    // 準備
    libraryStatus.current = "ready";
    const onOpen = vi.fn();
    render(<Board columns={[{ status: "todo", items: [item({ id: "T-1", status: "todo" }), item({ id: "T-3", status: "todo" })], excluded: false }]} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" onOpen={onOpen} onOpenAdded={vi.fn()} />);
    // 実行
    clickItem("T-3");
    // 検証
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen).toHaveBeenCalledWith({ id: "T-3", order: ["T-1", "T-3"] });
  });

  // 保存待ちの追加の押下は追加を開く（正常系）
  test("board_when_added_click", () => {
    // 準備
    libraryStatus.current = "ready";
    const onOpen = vi.fn();
    const onOpenAdded = vi.fn();
    render(<Board columns={[{ status: "todo", items: [], excluded: false }]} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" added={() => [{ item: item({ id: "E-1", status: "todo" }), mark: "pending" }]} onOpen={onOpen} onOpenAdded={onOpenAdded} />);
    // 実行
    clickItem("add:E-1");
    // 検証
    expect(onOpenAdded).toHaveBeenCalledTimes(1);
    expect(onOpenAdded).toHaveBeenCalledWith("E-1");
    expect(onOpen).not.toHaveBeenCalled();
  });

  // 再描画で列の並びと関数が変わった後は、最新の値で開く（正常系）
  test.each([
    { name: "item", key: "T-3", opened: [[{ id: "T-3", order: ["T-3"] }]], added: [] },
    { name: "added", key: "add:E-1", opened: [], added: [["E-1"]] },
  ])("board_when_callbacks_changed ($name)", ({ key, opened, added }) => {
    // 準備
    libraryStatus.current = "ready";
    const before = { onOpen: vi.fn(), onOpenAdded: vi.fn() };
    const after = { onOpen: vi.fn(), onOpenAdded: vi.fn() };
    const board = ({ ids, handlers }: { ids: string[]; handlers: typeof before }) => <Board columns={[{ status: "todo", items: ids.map((id) => item({ id, status: "todo" })), excluded: false }]} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" added={() => [{ item: item({ id: "E-1", status: "todo" }), mark: "pending" }]} {...handlers} />;
    const { rerender } = render(board({ ids: ["T-1", "T-3"], handlers: before }));
    rerender(board({ ids: ["T-3"], handlers: after }));
    // 実行
    clickItem(key);
    // 検証
    expect(after.onOpen.mock.calls).toEqual(opened);
    expect(after.onOpenAdded.mock.calls).toEqual(added);
    expect(before.onOpen).not.toHaveBeenCalled();
    expect(before.onOpenAdded).not.toHaveBeenCalled();
  });

  // 同じ ref を持つ要素へ切り替えると、ref に切り替えた先の要素が残る（正常系）
  test("board_when_scroll_ref_shared", () => {
    // 準備
    libraryStatus.current = "ready";
    const scrollRef = vi.fn();
    const { rerender } = render(<Board columns={[{ status: "todo", items: [item({ id: "T-1", status: "todo" })], excluded: false }]} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" onOpen={vi.fn()} onOpenAdded={vi.fn()} scrollRef={scrollRef} />);
    const board = viewElement().querySelector(".mdmark-view-board");
    // 実行
    rerender(<div ref={scrollRef} data-testid="table" />);
    // 検証
    expect(board).not.toBeNull();
    expect(scrollRef.mock.calls).toEqual([[board], [null], [screen.getByTestId("table")]]);
  });

  // mdmark を読み込めないときは理由を出す（異常系）
  test("board_when_library_failed", () => {
    // 準備
    libraryStatus.current = "failed";
    // 実行
    render(<Board columns={[{ status: "todo", items: [item({ id: "T-1", status: "todo" })], excluded: false }]} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" onOpen={vi.fn()} onOpenAdded={vi.fn()} />);
    // 検証
    expect(document.querySelector("mdmark-view")).toBeNull();
    expect(screen.getByText(/mdmark を読み込めないため/)).toBeInTheDocument();
  });

  // 列の中を並べ替える（正常系）
  test("board_when_sorted", () => {
    // 準備
    libraryStatus.current = "ready";
    const items = [item({ id: "T-1", status: "todo", updated: "2026-11-02T00:00:00+00:00" }), item({ id: "T-2", status: "todo", updated: "2026-11-20T00:00:00+00:00" }), item({ id: "T-3", status: "todo", updated: "2026-11-10T00:00:00+00:00" })];
    // 実行
    render(<Board columns={[{ status: "todo", items, excluded: false }]} sort="-updated" card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" onOpen={vi.fn()} onOpenAdded={vi.fn()} />);
    // 検証
    expect(viewElement().items.map((entry) => entry.key)).toEqual(["T-2", "T-3", "T-1"]);
  });

  // 開いている項目だけが変わった場合は、カードを描き直させない（正常系）
  test.each([
    { name: "selected", ids: ["T-1", "T-3"], selectedId: "T-3", expected: ["selected"] },
    { name: "items", ids: ["T-1"], selectedId: "T-1", expected: ["items"] },
  ])("board_when_only_selected_changed ($name)", ({ ids, selectedId, expected }) => {
    // 準備
    libraryStatus.current = "ready";
    const board = ({ shown, selected }: { shown: string[]; selected: string }) => <Board columns={[{ status: "todo", items: shown.map((id) => item({ id, status: "todo" })), excluded: false }]} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" selectedId={selected} onOpen={vi.fn()} onOpenAdded={vi.fn()} />;
    const { rerender } = render(board({ shown: ["T-1", "T-3"], selected: "T-1" }));
    const view = viewElement() as unknown as Record<string, unknown>;
    const assigned: string[] = [];
    for (const name of ["columns", "order", "columnEmptyText", "items", "renderCard", "selected"]) {
      const value = view[name];
      Object.defineProperty(view, name, { configurable: true, get: () => value, set: () => { assigned.push(name); } });
    }
    // 実行
    rerender(board({ shown: ids, selected: selectedId }));
    // 検証
    expect(assigned).toEqual(expected);
  });

  // mdmark を待つ間に、読み込み中の表示を出す（正常系）
  test.each([
    { name: "completed", failed: false },
    { name: "failed", failed: true },
  ])("board_when_library_loading ($name)", ({ failed }) => {
    // 準備
    vi.useFakeTimers();
    libraryStatus.current = null;
    holdLibraries(["mdmark"]);
    render(<Board columns={[{ status: "todo", items: [item({ id: "T-1", status: "todo" })], excluded: false }]} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" onOpen={vi.fn()} onOpenAdded={vi.fn()} />);
    // 実行
    act(() => { vi.advanceTimersByTime(1000); });
    // 検証
    expect(screen.getByRole("status").textContent).toBe("ボードを読み込んでいます");
    expect(document.querySelector("mdmark-view")).toBeNull();
    // 実行
    if (failed) failLibraries(["mdmark"]);
    act(() => { completeLibrary({ name: "mdmark", library: failed ? null : getLibrary("mdmark") }); });
    // 検証
    expect(screen.queryByRole("status")).toBeNull();
    expect(document.querySelector("mdmark-view") !== null).toBe(!failed);
    expect(screen.queryByText(/mdmark を読み込めないため、ボードを表示できません/) !== null).toBe(failed);
    // 後始末
    act(() => { releaseLibraries(); });
    vi.useRealTimers();
  });

  // カードを押すとその列の並びが渡る（正常系）
  test("board_when_open_order", async () => {
    // 準備
    libraryStatus.current = "ready";
    const onOpen = vi.fn();
    render(
      <Board
        columns={[
          { status: "todo", items: [item({ id: "T-1", status: "todo" })], excluded: false },
          { status: "doing", items: [item({ id: "T-2", status: "doing" }), item({ id: "T-3", status: "doing" })], excluded: false },
        ]}
        card={({ item: entry }) => <span>{entry.title}</span>}
        emptyText="項目はありません。"
        onOpen={onOpen}
        onOpenAdded={vi.fn()}
      />,
    );
    // 実行
    await userEvent.click(await screen.findByText("T-3の題"));
    // 検証
    await waitFor(() => { expect(onOpen).toHaveBeenCalledWith({ id: "T-3", order: ["T-2", "T-3"] }); });
  });
});

describe("Board のページ", () => {
  /** T-1〜T-51 の 51 件の `todo` と、T-60 の `doing` */
  const COLUMNS = [
    { status: "todo", items: Array.from({ length: 51 }, (_, at) => item({ id: `T-${String(at + 1)}`, status: "todo" })), excluded: false },
    { status: "doing", items: [item({ id: "T-60", status: "doing" })], excluded: false },
  ];

  /** `todo` のページを指定したボード */
  const pagedBoard = ({ page, onChange = vi.fn(), onOpen = vi.fn(), added = [] }: { page: number; onChange?: () => void; onOpen?: () => void; added?: string[] }) => (
    <TestProviders>
      <Board columns={COLUMNS} card={({ item: entry }) => <span>{entry.title}</span>} emptyText="項目はありません。" added={(status) => (status === "todo" ? added.map((id) => ({ item: item({ id, status }), mark: "pending" as const })) : [])} paging={{ pageOf: (status) => (status === "todo" ? page : 1), onChange, changed: new Set() }} onOpen={onOpen} onOpenAdded={vi.fn()} />
    </TestProviders>
  );

  /** 描かれた列 */
  const column = (status: string): HTMLElement => screen.getByRole("region", { name: status });

  afterEach(() => {
    useListOrderStore.getState().finishLocate();
  });

  // 列ごとに今のページのみを描く（正常系）
  test("board_when_paged", async () => {
    // 準備
    libraryStatus.current = "ready";
    // 実行
    render(pagedBoard({ page: 2, added: ["E-1"] }));
    // 検証
    expect(viewElement().items.map((entry) => entry.key)).toEqual(["add:E-1", "T-51", "T-60"]);
    expect(await within(column("todo")).findByRole("navigation", { name: "todoの列のページ" })).toBeInTheDocument();
    expect(within(column("todo")).getByRole("heading")).toHaveTextContent("todo 52");
    expect(within(column("doing")).queryByRole("navigation")).toBeNull();
    expect(viewElement().boardColumns?.["todo"]?.count).toBe(52);
  });

  // 列の末尾の要素を指定できない mdmark では、ページに分けずに全ての項目を描く（正常系）
  test("board_when_board_columns_unsupported", () => {
    // 準備
    libraryStatus.current = "ready";
    const get = vi.spyOn(customElements, "get").mockReturnValue(class extends HTMLElement {});
    // 実行
    render(pagedBoard({ page: 2 }));
    // 検証
    expect(viewElement().items).toHaveLength(52);
    expect(viewElement().boardColumns).toBeUndefined();
    expect(screen.queryByRole("navigation")).toBeNull();
    get.mockRestore();
  });

  // 切り替えた列の先頭を出し、フォーカスを保つ（正常系）
  test.each([
    { name: "no_request", locating: false, scrolled: 1 },
    { name: "locating", locating: true, scrolled: 0 },
  ])("board_when_page_turned ($name)", async ({ locating, scrolled }) => {
    // 準備
    libraryStatus.current = "ready";
    const scrollTo = vi.fn();
    Element.prototype.scrollTo = scrollTo;
    const onChange = vi.fn();
    const { rerender } = render(pagedBoard({ page: 1, onChange }));
    await userEvent.click(await screen.findByRole("button", { name: "次のページ" }));
    if (locating) act(() => { useListOrderStore.getState().requestLocate({ id: "T-51", tab: "tasks" }); });
    // 実行
    rerender(pagedBoard({ page: 2, onChange }));
    // 検証
    expect(onChange.mock.calls).toEqual([[{ status: "todo", page: 2 }]]);
    await waitFor(() => { expect(screen.getByRole("button", { name: "次のページ" })).toHaveFocus(); });
    await new Promise((resolve) => { requestAnimationFrame(() => { requestAnimationFrame(resolve); }); });
    expect(scrollTo).toHaveBeenCalledTimes(scrolled);
  });

  // 開いた並びは全てのページになる（正常系）
  test("board_when_open_from_other_page", () => {
    // 準備
    libraryStatus.current = "ready";
    const onOpen = vi.fn();
    render(pagedBoard({ page: 2, onOpen }));
    // 実行
    clickItem("T-51");
    // 検証
    expect(onOpen.mock.calls).toEqual([[{ id: "T-51", order: Array.from({ length: 51 }, (_, at) => `T-${String(at + 1)}`) }]]);
  });
});

describe("ItemCard", () => {
  // ボードの中で星を押すと onToggle だけを呼び、項目を開かない（正常系）
  test("item_card_when_favorite", async () => {
    // 準備
    const onToggle = vi.fn();
    const outside = vi.fn();
    const target: Item = { id: "T-1", title: "画面を作る", status: "未着手", created: "2026-11-01", updated: "2026-11-01" };
    render(
      <Board
        columns={[{ status: "未着手", items: [target], excluded: false }]}
        card={({ item }) => <ItemCard index={buildIndex(RECORDS as unknown as MindmapData)} lookup={sampleRecordLookup} item={item} meta={[]} links={[]} marks={undefined} comments={{}} edit={null} favorite={{ on: true, onToggle }} />}
        emptyText="なし"
        onOpen={outside}
        onOpenAdded={vi.fn()}
      />,
    );
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "画面を作るをお気に入りに登録" }));
    // 検証
    expect(onToggle).toHaveBeenCalledTimes(1);
    expect(outside).not.toHaveBeenCalled();
  });

  // chosen に含むカードだけに案の選択のマーカーを出す（正常系）
  test.each([
    { name: "chosen", id: "D-1", expected: true },
    { name: "not_chosen", id: "D-2", expected: false },
  ])("item_card_when_chosen ($name)", ({ id, expected }) => {
    // 準備
    const target: Item = { id, title: "保存先を決める", created: "2026-11-01", updated: "2026-11-01" };
    // 実行
    render(<ItemCard index={buildIndex(RECORDS as unknown as MindmapData)} lookup={sampleRecordLookup} item={target} meta={[]} links={[]} marks={undefined} comments={{ [id]: 3 }} chosen={new Set(["D-1"])} edit={null} />);
    // 検証
    const mark = screen.queryByText("案を選択済み");
    expect(mark !== null).toBe(expected);
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(mark === null || (mark.compareDocumentPosition(screen.getByText("3")) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0).toBe(true);
  });
});
