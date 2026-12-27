import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { useListOrderStore } from "@/shared/stores/list-order-store";
import { stubRecords } from "@/testing/msw/fixtures";
import { renderRoute } from "@/testing/render";

// ボードは mdmark の `<mdmark-view>` で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const DOCS = [
  { id: "A-10", title: "後の資料", status: "完成", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-20T00:00:00+00:00" },
  { id: "A-2", title: "前の資料", status: "下書き", created: "2026-11-02T00:00:00+00:00", updated: "2026-11-05T00:00:00+00:00" },
];

const cardTitles = async (): Promise<(string | null)[]> => (await screen.findAllByRole("heading", { level: 2 })).map((heading) => heading.textContent);

describe("DocsScreen", () => {
  // 既定はカードで、更新日時の新しい順（正常系）
  test("docs_screen", async () => {
    // 準備
    stubRecords({ docs: DOCS });
    // 実行
    renderRoute("/?tab=docs");
    // 検証
    expect(await cardTitles()).toEqual([expect.stringContaining("後の資料"), expect.stringContaining("前の資料")]);
    const sort = screen.getByRole("group", { name: "並べ替え" });
    expect(sort.querySelector("[aria-pressed='true']")).toHaveTextContent("更新日時");
  });

  // 連番を押すと sort=id（正常系）
  test("docs_screen_when_card_sort_id", async () => {
    // 準備
    stubRecords({ docs: DOCS });
    renderRoute("/?tab=docs");
    await cardTitles();
    const before = window.history.length;
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "連番" }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("sort")).toBe("id"); });
    expect(window.history.length).toBe(before + 1);
    expect(await cardTitles()).toEqual([expect.stringContaining("前の資料"), expect.stringContaining("後の資料")]);
  });

  // カードから開くと一覧の並びを持つ（正常系）
  test("docs_screen_when_open_from_list", async () => {
    // 準備
    stubRecords({ docs: DOCS });
    renderRoute("/?tab=docs");
    await cardTitles();
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "前の資料" }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("id")).toBe("A-2"); });
    expect(useListOrderStore.getState().orders).toEqual([["A-10", "A-2"]]);
    expect((window.history.state as { fromList?: boolean }).fromList).toBe(true);
  });

  // 「外部」の範囲は外部の資料のみを配信元の列つきで並べる（正常系）
  test.each([
    { name: "workspace", url: "/?tab=docs&view=table", shown: "作った資料", hidden: "外部の資料", sourceColumn: false, addable: true },
    { name: "external", url: "/?tab=external&view=table", shown: "外部の資料", hidden: "作った資料", sourceColumn: true, addable: false },
  ])("docs_screen_when_external ($name)", async ({ url, shown, hidden, sourceColumn, addable }) => {
    // 準備
    sessionStorage.clear();
    stubRecords({ docs: [{ id: "A-1", title: "作った資料", status: "下書き" }, { id: "A-2", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } }] });
    // 実行
    renderRoute(url);
    // 検証
    const row = (await screen.findByRole("cell", { name: shown })).closest("tr");
    expect(screen.queryByRole("cell", { name: hidden })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /配信元/ }) !== null).toBe(sourceColumn);
    if (sourceColumn) expect(row).toHaveTextContent("ext / develop");
    expect(screen.queryByRole("button", { name: "資料の項目を追加" }) !== null).toBe(addable);
  });

  // 外部の資料が 0 件なら無い理由と登録の方法を出す（正常系）
  test.each([
    { name: "cards", url: "/?tab=external" },
    { name: "table", url: "/?tab=external&view=table" },
  ])("docs_screen_when_external_empty ($name)", async ({ url }) => {
    // 準備
    sessionStorage.clear();
    stubRecords({ docs: [{ id: "A-1", title: "作った資料", status: "下書き" }] });
    // 実行
    renderRoute(url);
    // 検証
    expect(await screen.findByText(/^外部の資料はありません。/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2, name: /作った資料/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("cell", { name: "作った資料" })).not.toBeInTheDocument();
  });

  // 変換で表示する外部の資料は、表の形式の列が MD（正常系）
  test("docs_screen_when_converted_external", async () => {
    // 準備（前のテストが保存した形式の絞り込みを外す）
    sessionStorage.clear();
    stubRecords({
      docs: [...DOCS, { id: "A-4", title: "プロンプト 1", status: "下書き", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00", external: { source: "ext", ref: "develop", path: "content/prompts/p1.yaml" } }],
      external_docs: { "A-4": { status: "ok", missing: null, body: "# プロンプト 1", marked_body: null, body_format: "converted", conversion_error: null } },
    });
    // 実行
    renderRoute("/?tab=external&view=table");
    // 検証
    const row = (await screen.findByRole("cell", { name: "プロンプト 1" })).closest("tr");
    expect(row).toHaveTextContent("MD");
  });

  // カードの一覧とボードの列をページに分ける（正常系）
  test.each([
    { name: "cards", query: "&page=2", card: "[data-card]", pager: "資料の一覧のページ" },
    { name: "board", query: `&view=board&page.${encodeURIComponent("完成")}=2`, card: ".mdmark-view-card", pager: "完成の列のページ" },
  ])("docs_screen_when_paged ($name)", async ({ query, card, pager }) => {
    // 準備
    sessionStorage.clear();
    stubRecords({ docs: Array.from({ length: 51 }, (_, at) => ({ id: `A-${String(at + 1)}`, title: `${String(at + 1)} 件目の題`, status: "完成", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" })) });
    // 実行
    renderRoute(`/?tab=docs&sort=id${query}`);
    // 検証
    expect(await screen.findByText("51 件目の題")).toBeInTheDocument();
    expect(screen.getByRole("main").querySelectorAll(card)).toHaveLength(1);
    expect(await screen.findByRole("navigation", { name: pager })).toBeInTheDocument();
    await waitFor(() => { expect(Math.max(...useListOrderStore.getState().orders.map((order) => order.length))).toBe(51); });
  });
});
