import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { useFilterCandidatesStore } from "@/shared/stores/filter-candidates-store";
import { useListOrderStore } from "@/shared/stores/list-order-store";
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
    await waitFor(() => expect(useFilterCandidatesStore.getState().apply).not.toBeNull());
    const before = window.history.length;
    // 実行
    act(() => {
      useFilterCandidatesStore.getState().apply?.("status", "保留");
    });
    // 検証
    const status = useFilterCandidatesStore.getState().groups.find(({ key }) => key === "status");
    expect(status?.values.map(({ value }) => value)).toContain("保留");
    await waitFor(() => expect(new URLSearchParams(window.location.search).get("f.status")).toBe("保留"));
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
    await waitFor(() => expect([...container.querySelectorAll<HTMLElement>("[data-card]")].map((card) => card.dataset["card"])).toEqual(expected));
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

describe("ListScreen locate", () => {
  // 一覧で場所を表示すると、開いている項目の行・カードを画面に入れて依頼を終える（正常系）
  test.each([
    { view: "table", selector: 'tr[data-id="A-3"]', selected: (element: Element | null) => element?.hasAttribute("data-selected") },
    { view: "cards", selector: '[data-card="A-3"]', selected: (element: Element | null) => element?.hasAttribute("data-selected") },
    { view: "board", selector: 'mdmark-view [data-key="A-3"]', selected: (element: Element | null) => element?.getAttribute("aria-current") === "true" },
  ])("list_screen_when_locate ($view)", async ({ view, selector, selected }) => {
    // 準備
    stubRecords({
      docs: [
        { id: "A-1", title: "資料 1", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" },
        { id: "A-3", title: "資料 3", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-02T00:00:00+00:00" },
      ],
    });
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    const { container } = renderRoute(`/?tab=docs&view=${view}&id=A-3`);
    await screen.findAllByText("資料 3");
    // 実行
    act(() => {
      useListOrderStore.getState().requestLocate("A-3", "docs");
    });
    // 検証
    await waitFor(() => expect(useListOrderStore.getState().locating).toBeNull());
    const target = container.querySelector(selector);
    expect(scrolled.mock.contexts).toContain(target);
    expect(selected(target)).toBe(true);
  });

  // 別の種類の画面の一覧は依頼に触らず、移った先の一覧がスクロールして依頼を終える（正常系）
  test("list_screen_when_locate_other_tab", async () => {
    // 準備
    stubRecords({
      docs: [
        { id: "A-1", title: "資料 1", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" },
        { id: "A-3", title: "資料 3", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-02T00:00:00+00:00" },
      ],
    });
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    const { container } = renderRoute("/?tab=decisions&id=A-3");
    await screen.findAllByText("資料 3");
    // 実行
    act(() => {
      useListOrderStore.getState().requestLocate("A-3", "docs");
    });
    // 検証
    await new Promise((resolve) => window.setTimeout(resolve, 100));
    expect(useListOrderStore.getState().locating).toEqual({ id: "A-3", tab: "docs" });
    expect(scrolled).not.toHaveBeenCalled();
    // 実行
    act(() => {
      const state: unknown = window.history.state;
      window.history.replaceState(state, "", "/?tab=docs&id=A-3");
      window.dispatchEvent(new PopStateEvent("popstate", { state }));
    });
    // 検証
    await waitFor(() => expect(useListOrderStore.getState().locating).toBeNull());
    expect(scrolled.mock.contexts).toContain(container.querySelector('[data-card="A-3"]'));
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
    await waitFor(() => expect(scrolledTo(240)).toBe(true));
    // 実行（資料のタブへ戻る）
    await userEvent.click(within(nav).getByRole("link", { name: /資料/ }));
    // 検証
    await waitFor(() => expect(new URLSearchParams(window.location.search).get("f.status")).toBe("完成"));
    await waitFor(() => expect(scrolledTo(120)).toBe(true));
  });
});
