import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { useFilterCandidatesStore } from "@/shared/stores/filter-candidates-store";
import { useListOrderStore } from "@/shared/stores/list-order-store";
import { failLibraries, holdLibraries, releaseLibraries } from "@/testing/libraries";
import { holdFrames } from "@/testing/held-frames";
import { fakeViewTiming } from "@/testing/mdmark-elements";
import { stubRecords } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";

// ボードは mdmark の `<mdmark-view>` で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

describe("ListScreen", () => {
  // 絞り込みの値と値を加える処理をストアへ引き渡す（正常系）
  test("list_screen_when_candidates", async () => {
    // 準備
    stubRecords({ tasks: [{ id: "T-1", title: "作業 1", status: "保留", task_type: "作業" }] });
    const { unmount } = renderRoute("/?tab=tasks");
    await screen.findByText("作業 1");
    await waitFor(() => { expect(useFilterCandidatesStore.getState().apply).not.toBeNull(); });
    const before = window.history.length;
    // 実行
    act(() => {
      useFilterCandidatesStore.getState().apply?.({ key: "status", value: "保留" });
    });
    // 検証
    const status = useFilterCandidatesStore.getState().groups.find(({ key }) => key === "status");
    expect(status?.values.map(({ value }) => value)).toContain("保留");
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("f.status")).toBe("保留"); });
    expect(window.history.length).toBe(before + 1);
    // 実行
    unmount();
    // 検証
    expect(useFilterCandidatesStore.getState().groups).toEqual([]);
  });
});

describe("ListScreen favorites", () => {
  afterEach(() => {
    localStorage.clear();
  });

  // カードでお気に入りが先頭、お気に入りだけでチップが出る（正常系）
  test.each([
    { stored: {}, expected: ["A-3", "A-2", "A-1"], chip: false },
    { stored: { favoritesOnly: true }, expected: ["A-3"], chip: true },
  ])("list_screen_when_favorites $stored", async ({ stored, expected, chip }) => {
    // 準備
    localStorage.setItem("mindmap-preview", JSON.stringify(stored));
    stubRecords({
      favorites: ["A-3"],
      docs: [
        { id: "A-1", title: "資料 1", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" },
        { id: "A-2", title: "資料 2", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-03T00:00:00+00:00" },
        { id: "A-3", title: "資料 3", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-02T00:00:00+00:00" },
      ],
    });
    // 実行
    const { container } = renderRoute("/?tab=docs");
    await screen.findByText("資料 3");
    // 検証
    await waitFor(() => { expect([...container.querySelectorAll<HTMLElement>("[data-card]")].map((card) => card.dataset["card"])).toEqual(expected); });
    expect(screen.queryByRole("button", { name: "お気に入りのみ の条件を解除" }) !== null).toBe(chip);
  });
});

describe("ListScreen changed", () => {
  // 変更の条件で未読の変更がある項目だけを出す（正常系）
  test("list_screen_when_changed_only", async () => {
    // 準備
    stubRecords({
      tasks: [
        { id: "T-1", title: "作業 1", status: "保留", task_type: "作業" },
        { id: "T-2", title: "作業 2", status: "保留", task_type: "作業" },
      ],
      changes: {
        last_seq: 2,
        turn_seq: 0,
        turn_at: null,
        sets: [{ id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 2, added: [], changed: ["T-2"] }],
        pending: { added: [], changed: [] },
      },
    });
    // 実行
    renderRoute(`/?tab=tasks&f.changed=${encodeURIComponent("未読の変更あり")}`);
    // 検証
    expect(await screen.findByText("作業 2")).toBeInTheDocument();
    expect(screen.queryByText("作業 1")).toBeNull();
    expect(screen.getByText(/変更: 未読の変更あり/)).toBeInTheDocument();
  });
});

describe("ListScreen chosen", () => {
  // 送信前と送信済みの案の選択に案の選択のマーカーを出し、コメントの件数に数えない（正常系）
  test("list_screen_when_chosen", async () => {
    // 準備
    const options = [{ key: "A", content: "案 A" }, { key: "B", content: "案 B" }];
    stubRecords({
      decisions: [
        { id: "D-1", title: "送信前に選んだ題", status: "未決定", options },
        { id: "D-2", title: "送信済みで選んだ題", status: "未決定", options, user_choice: { key: "A", at: "2026-11-01T00:00:00+00:00" } },
        { id: "D-3", title: "選んでいない題", status: "未決定", options },
      ],
    });
    server.use(
      http.get("*/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", target: "D-1", loc: null, thread: null, choice: { key: "B" }, created: "2026-11-01T00:00:00+00:00" }], drafts: [] })),
    );
    // 実行
    renderRoute("/?tab=decisions&view=table");
    await screen.findByText("選んでいない題");
    // 検証
    const rowOf = (title: string) => screen.getByText(title).closest("tr");
    await waitFor(() => expect(rowOf("送信前に選んだ題")).toHaveTextContent("案を選択済み"));
    expect(rowOf("送信済みで選んだ題")).toHaveTextContent("案を選択済み");
    expect(rowOf("選んでいない題")).not.toHaveTextContent("案を選択済み");
    expect(rowOf("送信前に選んだ題")?.querySelector("[aria-label*='コメント']")).toBeNull();
  });

  // 返信を、そのスレッドが向けた項目のコメントの件数に数える（正常系）
  test("list_screen_when_comment_counts", async () => {
    // 準備
    const options = [{ key: "A", content: "案 A" }, { key: "B", content: "案 B" }];
    stubRecords({
      decisions: [
        { id: "D-1", title: "返信のある題", status: "未決定", options },
        { id: "D-2", title: "案を選んだ題", status: "未決定", options },
      ],
    });
    server.use(
      http.get("*/api/threads", () =>
        HttpResponse.json({ threads: [{ id: "TH-1", status: "open", summary: null, tags: [], target: "D-1", target_title: "返信のある題", loc: null, posts: [{ id: "TH-1-1", author: "ai", body: "質問", created: "2026-11-01T00:00:00+00:00", seen: true }], events: [] }] }),
      ),
      http.get("*/api/comments", () =>
        HttpResponse.json({
          items: [
            { id: "C-1", target: "D-1", loc: null, thread: null, body: "新規", created: "2026-11-01T00:00:00+00:00" },
            { id: "C-2", target: null, loc: null, thread: "TH-1", body: "返信", created: "2026-11-01T00:00:00+00:00" },
            { id: "C-3", target: "D-2", loc: null, thread: null, choice: { key: "B" }, created: "2026-11-01T00:00:00+00:00" },
          ],
          drafts: [],
        }),
      ),
    );
    // 実行
    renderRoute("/?tab=decisions&view=table");
    await screen.findByText("案を選んだ題");
    // 検証
    const rowOf = (title: string) => screen.getByText(title).closest("tr");
    await waitFor(() => expect(rowOf("返信のある題")).toHaveTextContent("コメント 2 件"));
    expect(rowOf("案を選んだ題")).not.toHaveTextContent("コメント");
  });
});

/** 資料 A-1・A-3 の記録 */
const LOCATED_DOCS = [
  { id: "A-1", title: "資料 1", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" },
  { id: "A-3", title: "資料 3", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-02T00:00:00+00:00" },
];

/** 一覧で場所を表示するを依頼する */
const requestLocate = ({ id, tab }: { id: string; tab: "docs" | "decisions" }): void => {
  act(() => {
    useListOrderStore.getState().requestLocate({ id, tab });
  });
};

/** スクロールした要素を記録する */
const recordScrolls = () => {
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = scrolled;
  return scrolled;
};

/** 依頼と、差し替えの設定を元に戻す */
const resetLocate = (): void => {
  useListOrderStore.getState().finishLocate();
  fakeViewTiming.delayed = false;
  releaseLibraries();
  window.innerWidth = 1024;
};

describe("ListScreen locate", () => {
  afterEach(resetLocate);

  // 一覧で場所を表示すると、開いている項目の行・カードを画面に入れ、フォーカスを移して依頼を終える（正常系）
  test.each([
    { view: "table", width: 1024, row: 'tr[data-id="A-3"]', target: 'button[data-id="A-3"]', selected: (element: Element | null) => element?.hasAttribute("data-selected") },
    { view: "cards", width: 1024, row: '[data-card="A-3"]', target: 'button[data-id="A-3"]', selected: (element: Element | null) => element?.hasAttribute("data-selected") },
    { view: "board", width: 1024, row: 'mdmark-view [data-key="A-3"]', target: 'mdmark-view [data-key="A-3"]', selected: (element: Element | null) => element?.getAttribute("aria-current") === "true" },
    { view: "table", width: 900, row: 'tr[data-id="A-3"]', target: null, selected: (element: Element | null) => element?.hasAttribute("data-selected") },
  ])("list_screen_when_locate ($view, $width)", async ({ view, width, row, target, selected }) => {
    // 準備
    window.innerWidth = width;
    stubRecords({ docs: LOCATED_DOCS });
    const scrolled = recordScrolls();
    renderRoute(`/?tab=docs&view=${view}&id=A-3`);
    await screen.findAllByText("資料 3");
    const main = screen.getByRole("main");
    await waitFor(() => { expect(main.querySelector(row)).not.toBeNull(); });
    // 実行
    requestLocate({ id: "A-3", tab: "docs" });
    // 検証
    await waitFor(() => { expect(useListOrderStore.getState().locating).toBeNull(); });
    expect(scrolled.mock.contexts).toContain(main.querySelector(row));
    expect(selected(main.querySelector(row))).toBe(true);
    if (target === null) expect(main).not.toContainElement(document.activeElement as HTMLElement);
    else expect(main.querySelector(target)).toHaveFocus();
  });

  // ほかの行の「前提」にある ID のボタンではなく、項目の行へ移る（正常系）
  test("list_screen_when_locate (prerequisite)", async () => {
    // 準備
    stubRecords({ decisions: [{ id: "D-1", title: "決め方 1", status: "未決定", related: [{ to: "D-3", type: "depends_on" }] }, { id: "D-3", title: "決め方 3", status: "未決定" }] });
    const scrolled = recordScrolls();
    renderRoute("/?tab=decisions&view=table&id=D-3");
    await screen.findAllByText("決め方 3");
    const main = screen.getByRole("main");
    await waitFor(() => { expect(main.querySelectorAll('button[data-id="D-3"]')).toHaveLength(2); });
    // 実行
    requestLocate({ id: "D-3", tab: "decisions" });
    // 検証
    await waitFor(() => { expect(useListOrderStore.getState().locating).toBeNull(); });
    expect(scrolled.mock.contexts).toEqual([main.querySelector('tr[data-id="D-3"]')]);
    expect(main.querySelector('tr[data-id="D-3"] button[data-id="D-3"]')).toHaveFocus();
  });

  // 別の種類の画面の一覧は依頼に触らず、移った先の一覧が描かれてから移す（正常系）
  test.each([
    { view: "cards", row: '[data-card="A-3"]', target: 'button[data-id="A-3"]' },
    { view: "board", row: 'mdmark-view [data-key="A-3"]', target: 'mdmark-view [data-key="A-3"]' },
  ])("list_screen_when_locate_other_tab ($view)", async ({ view, row, target }) => {
    // 準備
    fakeViewTiming.delayed = true;
    stubRecords({ docs: LOCATED_DOCS });
    const scrolled = recordScrolls();
    renderRoute("/?tab=decisions&id=A-3");
    await screen.findAllByText("資料 3");
    // 実行
    requestLocate({ id: "A-3", tab: "docs" });
    // 検証
    await new Promise((resolve) => window.setTimeout(resolve, 100));
    expect(useListOrderStore.getState().locating).toEqual({ id: "A-3", tab: "docs" });
    expect(scrolled).not.toHaveBeenCalled();
    // 実行
    act(() => {
      const state: unknown = window.history.state;
      window.history.replaceState(state, "", `/?tab=docs&view=${view}&id=A-3`);
      window.dispatchEvent(new PopStateEvent("popstate", { state }));
    });
    // 検証
    await waitFor(() => { expect(useListOrderStore.getState().locating).toBeNull(); });
    const main = screen.getByRole("main");
    expect(scrolled.mock.contexts).toContain(main.querySelector(row));
    expect(main.querySelector(target)).toHaveFocus();
  });

  // 並びに無い項目の依頼は、何もせずに終える（正常系）
  test("list_screen_when_locate_filtered", async () => {
    // 準備
    stubRecords({ docs: [LOCATED_DOCS[0], { ...LOCATED_DOCS[1], status: "完成" }] });
    const scrolled = recordScrolls();
    renderRoute(`/?tab=docs&view=table&f.status=${encodeURIComponent("下書き")}&id=A-3`);
    await screen.findAllByText("資料 1");
    // 実行
    requestLocate({ id: "A-3", tab: "docs" });
    // 検証
    await waitFor(() => { expect(useListOrderStore.getState().locating).toBeNull(); });
    expect(scrolled).not.toHaveBeenCalled();
    expect(screen.getByRole("main")).not.toContainElement(document.activeElement as HTMLElement);
  });

  // 移動先が描かれないまま終わる場合は、フォーカスを移さずに依頼を終える（異常系）
  test.each([
    { name: "failed", status: "failed" as const },
    { name: "view_switched", status: "loading" as const },
  ])("list_screen_when_locate_not_drawn ($name)", async ({ status }) => {
    // 準備
    if (status === "failed") failLibraries(["mdmark"]);
    else holdLibraries(["mdmark"]);
    stubRecords({ docs: LOCATED_DOCS });
    const scrolled = recordScrolls();
    renderRoute("/?tab=docs&view=board&id=A-3");
    await screen.findAllByText("資料 3");
    // 実行
    requestLocate({ id: "A-3", tab: "docs" });
    if (status === "loading") {
      expect(useListOrderStore.getState().locating).not.toBeNull();
      await userEvent.click(within(screen.getByRole("group", { name: "表示形式" })).getByRole("button", { name: "表" }));
      await waitFor(() => { expect(screen.getByRole("main").querySelector('tr[data-id="A-3"]')).not.toBeNull(); });
    }
    // 検証
    await waitFor(() => { expect(useListOrderStore.getState().locating).toBeNull(); });
    expect(scrolled).not.toHaveBeenCalled();
    expect(screen.getByRole("main").querySelector('button[data-id="A-3"]') ?? document.createElement("i")).not.toHaveFocus();
  });
});

describe("ListScreen arrow keys", () => {
  afterEach(resetLocate);

  const ROW = (id: string): string => `tr[data-id="${id}"] button[data-id="${id}"]`;
  const CARD = (id: string): string => `mdmark-view [data-key="${id}"]`;

  // 開いている項目の行・カードから ↑・↓ で前後の項目を開く（正常系）
  test.each([
    { name: "table_down", view: "table", open: "D-2", from: ROW("D-2"), keys: "{ArrowDown}", expected: "D-3", focused: ROW("D-3"), pushed: 1 },
    { name: "table_up", view: "table", open: "D-2", from: ROW("D-2"), keys: "{ArrowUp}", expected: "D-1", focused: ROW("D-1"), pushed: 1 },
    { name: "board_down", view: "board", open: "D-2", from: CARD("D-2"), keys: "{ArrowDown}", expected: "D-3", focused: CARD("D-3"), pushed: 1 },
    { name: "last", view: "table", open: "D-3", from: ROW("D-3"), keys: "{ArrowDown}", expected: "D-3", focused: null, pushed: 0 },
    { name: "modifier", view: "table", open: "D-2", from: ROW("D-2"), keys: "{Shift>}{ArrowDown}{/Shift}", expected: "D-2", focused: null, pushed: 0 },
    { name: "tag", view: "table", open: "D-2", from: 'tr[data-id="D-2"] button:not([data-id])', keys: "{ArrowDown}", expected: "D-2", focused: null, pushed: 0 },
    { name: "other_row", view: "table", open: "D-2", from: ROW("D-1"), keys: "{ArrowDown}", expected: "D-2", focused: null, pushed: 0 },
    { name: "not_from_list", view: "table", open: null, from: ROW("D-2"), keys: "{ArrowDown}", expected: "D-2", focused: null, pushed: 0 },
  ])("list_screen_when_arrow_key ($name)", async ({ view, open, from, keys, expected, focused, pushed }) => {
    // 準備
    stubRecords({ decisions: ["D-1", "D-2", "D-3"].map((id) => ({ id, title: `${id}の題`, status: "未決定", tags: [`札${id}`] })) });
    recordScrolls();
    renderRoute(`/?tab=decisions&view=${view}${open === null ? "&id=D-2" : ""}`);
    const main = await screen.findByRole("main");
    const pick = (selector: string): HTMLElement => {
      const element = main.querySelector<HTMLElement>(selector);
      if (element === null) throw new Error(`${selector} が無い`);
      return element;
    };
    const opened = (): string | null => new URLSearchParams(window.location.search).get("id");
    await waitFor(() => pick(from));
    if (open !== null) await userEvent.click(pick(view === "board" ? CARD(open) : ROW(open)));
    await waitFor(() => { expect(opened()).toBe(open ?? "D-2"); });
    await waitFor(() => { expect(main.querySelector('[aria-current="true"]')).not.toBeNull(); });
    act(() => { pick(from).focus(); });
    const before = window.history.length;
    // 実行
    await userEvent.keyboard(keys);
    // 検証
    if (pushed === 0) await new Promise((resolve) => window.setTimeout(resolve, 100));
    await waitFor(() => { expect(opened()).toBe(expected); });
    if (focused !== null) await waitFor(() => expect(pick(focused)).toHaveFocus());
    expect(window.history.length).toBe(before + pushed);
  });

  // 移動を描き終える前に続けて押しても、同じ項目を 2 回追加しない（正常系）
  test("list_screen_when_arrow_key (twice)", async () => {
    // 準備
    stubRecords({ decisions: ["D-1", "D-2", "D-3"].map((id) => ({ id, title: `${id}の題`, status: "未決定" })) });
    recordScrolls();
    renderRoute("/?tab=decisions&view=table");
    const main = await screen.findByRole("main");
    await waitFor(() => { expect(main.querySelector(ROW("D-2"))).not.toBeNull(); });
    await userEvent.click(main.querySelector(ROW("D-2")) ?? main);
    await waitFor(() => { expect(main.querySelector('[aria-current="true"]')).not.toBeNull(); });
    const row = main.querySelector<HTMLElement>(ROW("D-2"));
    act(() => { row?.focus(); });
    const before = window.history.length;
    // 実行
    act(() => {
      for (let count = 0; count < 2; count += 1) row?.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true, cancelable: true }));
    });
    // 検証
    await waitFor(() => expect(main.querySelector(ROW("D-3"))).toHaveFocus());
    expect(new URLSearchParams(window.location.search).get("id")).toBe("D-3");
    expect(window.history.length).toBe(before + 1);
  });

  // フォーカスを移し終える前に別の項目・画面へ移ったら依頼を終え、その後の ↑・↓ を受ける（正常系）
  test.each([
    { name: "closed", request: "D-2" },
    { name: "back", request: "D-2" },
    { name: "tab", request: "D-2" },
    { name: "clicked", request: "D-3" },
  ])("list_screen_when_locate_left ($name)", async ({ name, request }) => {
    // 準備（D-1 の後に D-2 を開き、描画を待つ処理を止めたまま依頼する）
    stubRecords({ decisions: ["D-1", "D-2", "D-3"].map((id) => ({ id, title: `${id}の題`, status: "未決定" })) });
    recordScrolls();
    renderRoute("/?tab=decisions&view=table");
    const row = (id: string): HTMLElement => {
      const element = screen.getByRole("main").querySelector<HTMLElement>(ROW(id));
      if (element === null) throw new Error(`${id} の行が無い`);
      return element;
    };
    const open = async (id: string): Promise<void> => {
      await userEvent.click(row(id));
      await waitFor(() => expect(row(id)).toHaveAttribute("aria-current", "true"));
    };
    await waitFor(() => row("D-1"));
    await open("D-1");
    await open("D-2");
    const frames = holdFrames();
    requestLocate({ id: request, tab: "decisions" });
    expect(useListOrderStore.getState().locating).not.toBeNull();
    // 実行
    if (name === "closed") await userEvent.click(within(screen.getByRole("complementary", { name: /詳細/ })).getByRole("button", { name: "詳細を閉じる" }));
    if (name === "back") act(() => { window.history.back(); });
    if (name === "tab") await userEvent.click(within(screen.getByRole("navigation", { name: "項目の種類" })).getByRole("link", { name: /タスク/ }));
    if (name === "clicked") await userEvent.click(row("D-1"));
    // 検証
    await waitFor(() => { expect(useListOrderStore.getState().locating).toBeNull(); });
    frames.release();
    // 実行（別の項目を開いて ↓ を押す）
    if (name === "tab") await userEvent.click(within(screen.getByRole("navigation", { name: "項目の種類" })).getByRole("link", { name: /検討事項/ }));
    if (name === "tab") await userEvent.click(await screen.findByRole("button", { name: "表" }));
    await waitFor(() => row("D-1"));
    await open("D-1");
    act(() => { row("D-1").focus(); });
    await userEvent.keyboard("{ArrowDown}");
    // 検証
    await waitFor(() => expect(row("D-2")).toHaveFocus());
    expect(new URLSearchParams(window.location.search).get("id")).toBe("D-2");
  });
});

describe("ListScreen scope", () => {
  const SCOPED_DOCS = [
    { id: "A-1", title: "作った資料", status: "完成", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" },
    { id: "A-2", title: "外部の資料", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-02T00:00:00+00:00", external: { source: "ext", ref: "develop", path: "docs/a.md" } },
  ];

  afterEach(() => {
    sessionStorage.clear();
  });

  // 並べる項目を絞り、項目の追加を出さず、0 件の中身を表示形式によらず出す（正常系）
  test.each([
    { name: "cards", url: "/?tab=external", docs: SCOPED_DOCS, shown: true },
    { name: "table", url: "/?tab=external&view=table", docs: SCOPED_DOCS, shown: true },
    { name: "empty_cards", url: "/?tab=external", docs: SCOPED_DOCS.slice(0, 1), shown: false },
    { name: "empty_table", url: "/?tab=external&view=table", docs: SCOPED_DOCS.slice(0, 1), shown: false },
  ])("list_screen_when_scoped ($name)", async ({ url, docs, shown }) => {
    // 準備
    stubRecords({ docs });
    // 実行
    renderRoute(url);
    // 検証
    const main = await screen.findByRole("main");
    await waitFor(() => expect(within(main).getByRole("group", { name: "表示形式" })).toBeInTheDocument());
    if (shown) expect((await within(main).findAllByText("外部の資料")).length).toBeGreaterThan(0);
    else expect(await within(main).findByText(/^外部の資料はありません。/)).toBeInTheDocument();
    expect(within(main).queryByText("作った資料")).toBeNull();
    expect(within(main).queryByRole("button", { name: "資料の項目を追加" })).toBeNull();
  });

  // 絞り込みの条件とスクロール位置を画面（`tab`）ごとに残す（正常系）
  test("list_screen_when_tab_state_separated", async () => {
    // 準備
    stubRecords({ docs: SCOPED_DOCS });
    sessionStorage.setItem("mindmap-list-scroll", JSON.stringify({ "docs:cards": { top: 120, left: 0 }, "external:cards": { top: 240, left: 0 } }));
    renderRoute("/?tab=docs&f.status=%E5%AE%8C%E6%88%90");
    const main = await screen.findByRole("main");
    await within(main).findByRole("heading", { level: 2, name: /作った資料/ });
    const nav = screen.getByRole("navigation", { name: "項目の種類" });
    const scrolledTo = (top: number): boolean => [...document.querySelectorAll<HTMLElement>("main *")].some((element) => element.scrollTop === top);
    // 実行（「外部」タブへ移る）
    await userEvent.click(within(nav).getByRole("link", { name: /外部/ }));
    // 検証
    expect(await within(screen.getByRole("main")).findByRole("heading", { level: 2, name: /外部の資料/ })).toBeInTheDocument();
    expect(new URLSearchParams(window.location.search).get("f.status")).toBeNull();
    await waitFor(() => { expect(scrolledTo(240)).toBe(true); });
    // 実行（資料のタブへ戻る）
    await userEvent.click(within(nav).getByRole("link", { name: /資料/ }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("f.status")).toBe("完成"); });
    await waitFor(() => { expect(scrolledTo(120)).toBe(true); });
  });
});

describe("ListScreen drawer", () => {
  // ドロワーを開いている間、描き直した一覧も操作できない（正常系）
  test("list_screen_when_drawer_inert", async () => {
    // 準備
    stubRecords({ docs: [{ id: "A-1", title: "完成した資料", status: "完成" }, { id: "A-2", title: "下書きの資料", status: "下書き", tags: [{ name: "画面" }] }] });
    renderRoute("/?tab=docs&f.status=完成");
    await screen.findByText("完成した資料");
    const inert = (element: Element): boolean => element.closest("[inert]") !== null;
    await userEvent.click(screen.getByRole("button", { name: /^絞り込み/ }));
    const drawer = await screen.findByRole("dialog", { name: "絞り込み" });
    const tag = await within(drawer).findByRole("checkbox", { name: /画面/ });
    // 実行（該当が 0 件になる条件を選ぶ）
    await userEvent.click(tag);
    // 検証
    await waitFor(() => { expect(screen.queryByText("完成した資料")).toBeNull(); });
    const empty = screen.getByText(/ありません/);
    expect([empty, screen.getByRole("group", { name: "表示形式" }), screen.getByRole("button", { name: /状態.*完成.*(外|解除)/ })].map(inert)).toEqual([true, true, true]);
    expect(inert(drawer)).toBe(false);
    // 実行（条件を解除する）
    await userEvent.click(within(drawer).getByRole("checkbox", { name: /画面/ }));
    // 検証
    expect(inert(await screen.findByText("完成した資料"))).toBe(true);
    expect(inert(drawer)).toBe(false);
    // 実行（ドロワーを閉じる）
    await userEvent.click(screen.getByRole("button", { name: "絞り込みを閉じる" }));
    // 検証
    await waitFor(() => { expect(document.querySelector("[inert]")).toBeNull(); });
  });
});
