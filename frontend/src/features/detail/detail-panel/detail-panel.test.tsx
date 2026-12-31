import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSearch } from "@tanstack/react-router";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { describe, expect, onTestFinished, test, vi } from "vitest";

import { DetailPanel } from "@/features/detail/detail-panel/detail-panel";
import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { watchFonts } from "@/shared/core/font-load";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { invalidatePreview } from "@/shared/hooks/preview-queries";
import { writePrefs, type DetailTab } from "@/shared/stores/prefs-store";
import { useListOrderStore } from "@/shared/stores/list-order-store";
import { showLocation } from "@/shared/stores/location-highlight-store";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { usePanelWidthStore } from "@/shared/stores/panel-width-store";
import { getLibrary } from "@/testing/libraries";
import { holdFrames } from "@/testing/held-frames";
import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter, renderRoute } from "@/testing/render";

vi.mock("@/shared/core/font-load", () => ({ watchFonts: vi.fn(() => () => undefined) }));
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const decision = {
  id: "D-1",
  title: "D-1の題",
  status: "未決定",
  body: "docs/D-1.md",
  options: [{ key: "A", content: "案 A" }],
  history: [{ seq: 2, at: "2026-11-02T00:00:00+00:00", before: {}, body_diff: [{ line: 1, now: ["今の行"], before: ["前の行"] }] }],
};
// 見出しの切り替えのボタン
const headerTab = ({ panel, name }: { panel: HTMLElement; name: string | RegExp }): HTMLElement => within(within(panel).getByRole("group", { name: "詳細の表示" })).getByRole("button", { name });
const changes = { last_seq: 2, sets: [{ id: "V-2", at: "2026-11-02T00:00:00+00:00", summary: "2 回目", until_seq: 2, added: [], changed: ["D-1"] }, { id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 1, added: [], changed: [] }], pending: { added: [], changed: [] } };

/** 本文を mdmark の配布物の `render` で描き、テストの後に戻す（配布物は大きいため、使用するテストの中で読み込む） */
const stubMdmarkRender = async (): Promise<void> => {
  const { renderedMdmark } = await import("@/testing/mdmark-render");
  const library = getLibrary("mdmark") as { mount: unknown; render?: unknown };
  library.render = renderedMdmark.render;
  const mount = vi.spyOn(library as { mount: typeof renderedMdmark.mount }, "mount").mockImplementation(renderedMdmark.mount);
  onTestFinished(() => {
    mount.mockRestore();
    sessionStorage.clear();
  });
};

describe("DetailPanel", () => {
  // 項目を描く（正常系）
  test("detail_panel", async () => {
    // 準備
    stubRecords({ decisions: [decision, { id: "D-2", title: "D-2の題", status: "未決定", related: [{ to: "D-1", type: "depends_on" }] }], bodies: { "docs/D-1.md": "本文の文" } });
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    // 検証
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    expect(panel).toHaveTextContent("D-1の題");
    expect(panel).toHaveTextContent("案 A");
    expect(panel).toHaveTextContent("本文の文");
    await userEvent.click(headerTab({ panel, name: "関連" }));
    expect(panel).toHaveTextContent("D-2の題");
  });

  // タイトルが空の項目は見出しに ID を出す（正常系）
  test.each([
    { name: "empty", title: "", expected: "D-1" },
    { name: "blank", title: "  ", expected: "D-1" },
    { name: "titled", title: "決め方", expected: "決め方" },
  ])("detail_panel_when_title_empty ($name)", async ({ title, expected }) => {
    // 準備
    stubRecords({ decisions: [{ ...decision, title }], bodies: { "docs/D-1.md": "本文の文" } });
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    // 検証
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const heading = await within(panel).findByRole("heading", { level: 2 });
    expect(heading.textContent.trim()).toBe(expected);
  });

  // 本文の差分（正常系）
  test("detail_panel_when_diff", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "今の行\n" }, changes });
    // 実行
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    // 検証
    expect(await screen.findByRole("group", { name: "本文の差分の見せ方" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "描いた結果" })).toHaveAttribute("aria-pressed", "true");
  });

  // 変更の無い資料でも、差分の時点を選んでいることを本文へ伝える（正常系）
  test.each([
    { name: "no_diff", url: "/?tab=docs&id=A-1", expanded: "true" },
    { name: "unchanged_in_diff", url: "/?tab=docs&id=A-1&diff=V-2", expanded: "false" },
  ])("detail_panel_when_unchanged_in_diff ($name)", async ({ url, expanded }) => {
    // 準備（V-2 は D-1 のみを変えたまとまり）
    await stubMdmarkRender();
    sessionStorage.setItem("mindmap-body-sections", JSON.stringify({ "A-1": { 記録: { open: true, marker: "closed" } } }));
    stubRecords({
      decisions: [decision],
      docs: [{ id: "A-1", title: "A-1の題", body: "../docs/A-1.mark.md" }],
      bodies: { "docs/D-1.md": "今の行\n", "../docs/A-1.mark.md": '## 記録\n<!-- section: {"open": false} -->\n\n記録の段落\n' },
      changes,
    });
    // 実行
    renderRoute(url);
    // 検証
    expect(await screen.findByRole("button", { name: "記録を開閉" })).toHaveAttribute("aria-expanded", expanded);
  });

  // 本文のスクロール位置へ戻す（正常系）
  test("detail_panel_when_body_scroll_saved", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    sessionStorage.setItem("mindmap-body-scroll", '{"D-1":{"main":80}}');
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const body = panel.querySelector<HTMLElement>(".panel-body");
    // 検証
    await waitFor(() => { expect(body?.scrollTop).toBe(80); });
    sessionStorage.clear();
  });

  // 書体の適用で本文のタイトルがスクロールの外に出たら、見出しにタイトルを出す（正常系）
  test("detail_panel_when_fonts_applied", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    let bottom = 60;
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      return { top: this.matches(".panel-body") ? 40 : 0, bottom, left: 0, right: 0, width: 0, height: 0, x: 0, y: 0 } as DOMRect;
    });
    onTestFinished(() => { vi.restoreAllMocks(); });
    vi.mocked(watchFonts).mockClear();
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const title = await waitFor(() => {
      const found = panel.querySelector<HTMLElement>('[title="D-1の題"][data-hidden]');
      expect(found).not.toBeNull();
      return found;
    });
    // 実行
    bottom = 20;
    act(() => { vi.mocked(watchFonts).mock.calls.forEach(([onApplied]) => { onApplied(); }); });
    // 検証
    expect(title).not.toHaveAttribute("data-hidden");
  });

  // ワークスペースごとのキーに残した幅で開く（正常系）
  test("detail_panel_when_width_saved", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    // 880px が上限（表示の幅 − 400）に収まる表示の幅
    window.innerWidth = 1440;
    localStorage.setItem("mindmap-panel-width:mindstella-x-1", "880");
    localStorage.setItem("mindmap-panel-width", "1000");
    // 実行
    renderRoute("/w/mindstella-x-1/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 検証
    expect(panel.style.width).toBe("880px");
    localStorage.clear();
    window.history.replaceState(null, "", "/");
  });

  // 編集の表示（正常系）
  test("detail_panel_when_editing", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    renderRoute("/?tab=decisions&id=D-1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "編集する" }));
    // 検証
    expect(await screen.findByRole("textbox", { name: "タイトル" })).toHaveValue("D-1の題");
  });

  // 下端にコメント（正常系）
  test("detail_panel_when_comments", async () => {
    // 準備
    stubRecords({ decisions: [decision], changes });
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 検証
    const input = await within(panel).findByRole("textbox", { name: /D-1 へのコメント/ });
    expect(within(panel).getByRole("region", { name: "詳細の本文" })).not.toContainElement(input);
    await userEvent.click(headerTab({ panel, name: /^コメント/ }));
    expect(within(panel).getByRole("region", { name: "詳細の本文" })).toContainElement(within(panel).getByRole("heading", { name: "レビュー中のコメント" }));
  });
  // 開いたときから見出しに切り替えのボタンを出す（正常系）
  test.each([
    { name: "reading", editing: false },
    { name: "editing", editing: true },
  ])("detail_panel_when_header_tabs ($name)", async ({ editing }) => {
    // 準備
    stubRecords({ decisions: [{ ...decision, history: [] }], bodies: { "docs/D-1.md": "本文" } });
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const before = window.location.search;
    // 編集の表示は編集のトグルで切り替える（トグルの有無だけが分岐の条件）
    await (editing ? userEvent.click(within(panel).getByRole("button", { name: "編集する" })) : Promise.resolve());
    const group = within(panel).queryByRole("group", { name: "詳細の表示" });
    // 検証
    expect(group !== null).toBe(!editing);
    expect(within(panel).queryByRole("tab")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /コメントの一覧を開く/ })).not.toBeInTheDocument();
    expect(group === null || ["本文", "関連"].every((name) => within(group).queryByRole("button", { name }) !== null)).toBe(true);
    expect(group === null || within(group).getByRole("button", { name: "本文" }).getAttribute("aria-pressed") === "true").toBe(true);
    // 実行
    await (group === null ? Promise.resolve() : userEvent.click(within(group).getByRole("button", { name: /^コメント/ })));
    // 検証
    expect(group === null || within(group).getByRole("button", { name: /^コメント/ }).getAttribute("aria-pressed") === "true").toBe(true);
    expect(group === null || within(within(panel).getByRole("region", { name: "詳細の本文" })).queryByRole("heading", { name: "レビュー中のコメント" }) !== null).toBe(true);
    expect(window.location.search).toBe(before);
  });
  // 見出しのボタンで関連へ切り替え、項目を移ると本文に戻る（正常系）
  test("detail_panel_when_tabs", async () => {
    // 準備
    stubRecords({ decisions: [decision, { id: "D-2", title: "D-2の題", status: "未決定", related: [{ to: "D-1", type: "see_also" }] }], bodies: { "docs/D-1.md": "本文の文" } });
    renderRoute("/?tab=decisions&id=D-2");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 実行
    await userEvent.click(headerTab({ panel, name: "関連" }));
    // 検証
    expect(within(panel).getByRole("heading", { name: "関連する項目" })).toBeInTheDocument();
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: /D-1/ }));
    // 検証
    await waitFor(() => expect(panel).toHaveTextContent("D-1の題"));
    expect(headerTab({ panel, name: "本文" })).toHaveAttribute("aria-pressed", "true");
  });

  // タブごとの本文のスクロール位置へ戻す（正常系）
  test.each([
    { name: "h なし", path: "/?tab=decisions&id=D-1", main: [300, 300] },
    { name: "h を指定", path: "/?tab=decisions&id=D-1&h=%E4%BF%9D%E5%AD%98%E5%85%88", main: [null, null] },
  ])("detail_panel_when_tab_scroll_restored ($name)", async ({ path, main }) => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "<h2>保存先</h2>" } });
    // 見出しへスクロールできるように、見出しを画面に描いたものとして扱う
    Element.prototype.scrollIntoView = vi.fn();
    const rects = vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
    sessionStorage.setItem("mindmap-body-scroll", '{"D-1":{"main":300,"related":120}}');
    renderRoute(path);
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const scroller = (): HTMLElement => within(panel).getByRole("region", { name: "詳細の本文" });
    // 検証（開いたとき）
    await waitFor(() => { expect(main[0] === null ? scroller().scrollTop !== 300 : scroller().scrollTop === main[0]).toBe(true); });
    // 実行（関連へ切り替え、200 までスクロールする）
    await userEvent.click(headerTab({ panel, name: "関連" }));
    // 検証
    await waitFor(() => { expect(scroller().scrollTop).toBe(120); });
    // 実行
    scroller().scrollTop = 200;
    fireEvent.scroll(scroller());
    await userEvent.click(headerTab({ panel, name: "本文" }));
    // 検証
    expect(JSON.parse(sessionStorage.getItem("mindmap-body-scroll") ?? "null")).toMatchObject({ "D-1": { related: 200 } });
    await waitFor(() => { expect(main[1] === null ? scroller().scrollTop !== 300 : scroller().scrollTop === main[1]).toBe(true); });
    sessionStorage.clear();
    rects.mockRestore();
  });

  // 本文のスクロール領域に項目とタブごとの識別子を付ける（正常系）
  test("detail_panel_when_scroll_id", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const scroller = (): HTMLElement => within(panel).getByRole("region", { name: "詳細の本文" });
    // 検証（開いたとき）
    expect(scroller()).toHaveAttribute("data-scroll-restoration-id", "detail:D-1:main");
    // 実行
    await userEvent.click(headerTab({ panel, name: "関連" }));
    // 検証
    expect(scroller()).toHaveAttribute("data-scroll-restoration-id", "detail:D-1:related");
  });

  // 上限は表示の幅から余白を引いた幅で、左のパネルの幅によらない（正常系）
  test("detail_panel_when_over_max", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    window.innerWidth = 1440;
    usePanelWidthStore.setState({ leftWidth: 960 });
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const separator = within(panel).getByRole("separator", { name: "詳細パネルの幅" });
    // 実行
    fireEvent.keyDown(separator, { key: "End" });
    // 検証
    expect(separator).toHaveAttribute("aria-valuemax", "1396");
    await waitFor(() => { expect(panel.style.width).toBe("1396px"); });
    usePanelWidthStore.setState({ leftWidth: null, detailWidth: null });
    sessionStorage.clear();
  });

  // 窓の幅を狭めると上限と幅が追従する（正常系）
  test("detail_panel_when_viewport_resized", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    window.innerWidth = 1440;
    usePanelWidthStore.setState({ detailWidth: 1300 });
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const separator = within(panel).getByRole("separator", { name: "詳細パネルの幅" });
    expect(panel.style.width).toBe("1300px");
    // 実行
    act(() => {
      window.innerWidth = 1100;
      window.dispatchEvent(new Event("resize"));
    });
    // 検証
    await waitFor(() => expect(separator).toHaveAttribute("aria-valuemax", "1056"));
    expect(panel.style.width).toBe("1056px");
    usePanelWidthStore.setState({ leftWidth: null, detailWidth: null });
    sessionStorage.clear();
  });

  // 左のパネルと重なる間は、最後に操作した側を前に出す（正常系）
  test.each([
    { name: "開いた直後", overlapsLeft: true, operate: (): Promise<void> => Promise.resolve(), expected: "front" },
    {
      name: "左のパネルを前に出した",
      overlapsLeft: true,
      operate: (): Promise<void> => {
        act(() => { usePanelFrontStore.getState().bringToFront("left"); });
        return Promise.resolve();
      },
      expected: "back",
    },
    {
      name: "本文を押した",
      overlapsLeft: true,
      operate: async (): Promise<void> => {
        act(() => { usePanelFrontStore.getState().bringToFront("left"); });
        fireEvent.pointerDown(await screen.findByText("D-1の本文"));
      },
      expected: "front",
    },
    {
      name: "関係する項目へ移った",
      overlapsLeft: true,
      operate: async (): Promise<void> => {
        act(() => { usePanelFrontStore.getState().bringToFront("left"); });
        const panel = screen.getByRole("complementary", { name: /詳細/ });
        await userEvent.click(headerTab({ panel, name: "関連" }));
        act(() => { usePanelFrontStore.getState().bringToFront("left"); });
        await userEvent.click(within(panel).getByRole("link", { name: /D-8/ }));
      },
      expected: "front",
    },
    { name: "重ならない", overlapsLeft: false, operate: (): Promise<void> => Promise.resolve(), expected: null },
  ])("detail_panel_front_when_operated: $name", async ({ overlapsLeft, operate, expected }) => {
    // 準備
    window.innerWidth = 1440;
    const linked = { ...decision, related: [{ to: "D-8", type: "depends_on" }] };
    const target = { id: "D-8", title: "D-8の題", status: "未決定" };
    const data = { ...RECORDS, decisions: [linked, target], bodies: { "docs/D-1.md": "D-1の本文" } } as unknown as MindmapData;
    stubRecords({ decisions: [linked, target], bodies: { "docs/D-1.md": "D-1の本文" } });
    server.use(http.get("*/api/transcription", () => HttpResponse.json({ available: false, reason: null, detail: null, presets: [], preset: null })));
    const Harness = () => {
      const search = useSearch({ strict: false });
      const [selection, setSelection] = useState<{ id: string; tab: DetailTab } | null>(null);
      return <DetailPanel id={search.id ?? "D-1"} index={buildIndex(data)} overlapsLeft={overlapsLeft} selection={selection} onSelectTab={setSelection} />;
    };
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-1", ui: <Harness /> });
    await screen.findByRole("complementary", { name: /詳細/ });
    // 実行
    await operate();
    // 検証
    const panel = screen.getByRole("complementary", { name: /詳細/ });
    await waitFor(() => {
      if (expected === null) {
        expect(panel).not.toHaveAttribute("data-layer");
      } else {
        expect(panel).toHaveAttribute("data-layer", expected);
      }
    });
    usePanelFrontStore.setState({ front: "left" });
  });
  // raised でグレーアウトの上に出す（正常系）
  test.each([
    { raised: true, expected: true },
    { raised: false, expected: false },
  ])("detail_panel_when_raised（$raised）", async ({ raised, expected }) => {
    // 準備
    const data = { ...RECORDS, decisions: [decision], bodies: { "docs/D-1.md": "本文" } } as unknown as MindmapData;
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    server.use(http.get("*/api/transcription", () => HttpResponse.json({ available: false, reason: null, detail: null, presets: [], preset: null })));
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-1", ui: <DetailPanel id="D-1" index={buildIndex(data)} raised={raised} selection={null} onSelectTab={() => undefined} /> });
    // 検証
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    if (expected) expect(panel).toHaveAttribute("data-raised");
    else expect(panel).not.toHaveAttribute("data-raised");
  });

  // 後ろの画面の間は操作できない（正常系）
  test.each([true, false])("detail_panel_when_inert (%s)", async (inert) => {
    // 準備
    const data = { ...RECORDS, decisions: [decision], bodies: { "docs/D-1.md": "本文" } } as unknown as MindmapData;
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    server.use(http.get("*/api/transcription", () => HttpResponse.json({ available: false, reason: null, detail: null, presets: [], preset: null })));
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-1", ui: <DetailPanel id="D-1" index={buildIndex(data)} inert={inert} selection={null} onSelectTab={() => undefined} /> });
    // 検証
    expect((await screen.findByRole("complementary", { name: /詳細/ })).hasAttribute("inert")).toBe(inert);
  });

  // 幅 900px 以下でコメントの一覧から開いた詳細を前に出す（正常系）
  test.each([
    { raised: true, expected: true },
    { raised: false, expected: false },
  ])("detail_panel_when_raised_narrow（$raised）", async ({ raised, expected }) => {
    // 準備
    const data = { ...RECORDS, decisions: [decision], bodies: { "docs/D-1.md": "本文" } } as unknown as MindmapData;
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    server.use(http.get("*/api/transcription", () => HttpResponse.json({ available: false, reason: null, detail: null, presets: [], preset: null })));
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-1", ui: <DetailPanel id="D-1" index={buildIndex(data)} raised={raised} selection={null} onSelectTab={() => undefined} /> });
    // 検証
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    expect(panel.hasAttribute("data-raised")).toBe(expected);
  });

  // 案を選ぶと案の選択を溜め、選び直すと書き換え、取り消すと削除する（正常系）
  test("detail_panel_when_choose_option", async () => {
    // 準備
    const user = userEvent.setup();
    const calls: { method: string; path: string; body: unknown }[] = [];
    let items: { id: string; target: string; loc: null; thread: null; body: string | null; choice: { key: string }; created: string }[] = [];
    server.use(
      http.get("*/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.post("*/api/comments", async ({ request }) => {
        const body = (await request.json()) as { target: string; choice: { key: string } };
        calls.push({ method: "POST", path: "/api/comments", body });
        items = [{ id: "C-1", target: body.target, loc: null, thread: null, body: null, choice: body.choice, created: "2026-11-04T02:21:00+00:00" }];
        return HttpResponse.json({ id: "C-1", created: "2026-11-04T02:21:00+00:00", count: 1 }, { status: 201 });
      }),
      http.patch("*/api/comments/:id", async ({ params, request }) => {
        const body = (await request.json()) as { choice: { key: string } };
        calls.push({ method: "PATCH", path: `/api/comments/${String(params["id"])}`, body });
        items = items.map((item) => ({ ...item, choice: body.choice, body: null }));
        return HttpResponse.json({ id: params["id"], body: null, loc: null, choice: body.choice });
      }),
      http.delete("*/api/comments/:id", ({ params }) => {
        calls.push({ method: "DELETE", path: `/api/comments/${String(params["id"])}`, body: null });
        const removed = items[0];
        items = [];
        return HttpResponse.json({ ...removed, count: 0 });
      }),
    );
    stubRecords({ decisions: [{ ...decision, options: [{ key: "A", content: "案 A" }, { key: "B", content: "案 B" }] }], bodies: { "docs/D-1.md": "本文" } });
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 実行（案 A を選ぶ）
    await user.click(within(panel).getByRole("button", { name: "案 A を選ぶ" }));
    // 実行（案 B を選び直す）
    await user.click(await within(panel).findByRole("button", { name: "案 B を選ぶ" }));
    // 実行（選択を取り消す）
    await user.click(await within(panel).findByRole("button", { name: "案 B を選んでいます（未送信）" }));
    // 検証
    await waitFor(() => { expect(calls).toEqual([
        { method: "POST", path: "/api/comments", body: { target: "D-1", choice: { key: "A" } } },
        { method: "PATCH", path: "/api/comments/C-1", body: { choice: { key: "B" } } },
        { method: "DELETE", path: "/api/comments/C-1", body: null },
      ]); },
    );
  });

  // 記録の利用者の選択を送信済みで出し、決定済みではトグルを出さない。差分の表示の間は今の案にだけトグルを出す（正常系）
  test.each([
    { name: "user_choice", url: "/?tab=decisions&id=D-1", sent: 1, choosable: ["A"] },
    { name: "decided", url: "/?tab=decisions&id=D-2", sent: 0, choosable: [] as string[] },
    { name: "diff", url: "/?tab=decisions&id=D-1&diff=V-1", sent: 1, choosable: ["A"] },
  ])("detail_panel_when_user_choice ($name)", async ({ url, sent, choosable }) => {
    // 準備（V-1 の時点は案 A・B・C、今は案 A・B）
    const options = [{ key: "A", content: "案 A" }, { key: "B", content: "案 B" }];
    const history = [{ seq: 2, at: "2026-11-02T00:00:00+00:00", before: { options: [...options, { key: "C", content: "案 C" }] }, body_diff: [] }];
    stubRecords({
      decisions: [
        { ...decision, options, history, user_choice: { key: "B", at: "2026-11-03T00:00:00+00:00" } },
        { id: "D-2", title: "D-2の題", status: "決定済み", options: [{ key: "A", content: "案 A", adopted: true }, { key: "B", content: "案 B" }] },
      ],
      bodies: { "docs/D-1.md": "今の行\n" },
      changes,
    });
    // 実行
    renderRoute(url);
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await within(panel).findByText("案 B");
    // 検証
    const sentToggles = within(panel).queryAllByRole("button", { name: "案 B を選んでいます（送信済み）" });
    expect(sentToggles).toHaveLength(sent);
    expect(sentToggles.every((toggle) => toggle.closest("[data-chosen]")?.hasAttribute("data-sent") === true)).toBe(true);
    expect(within(panel).queryAllByRole("button", { name: /^案 [A-C] を選ぶ$/ }).map((toggle) => toggle.getAttribute("aria-label"))).toEqual(choosable.map((key) => `案 ${key} を選ぶ`));
  });

  // 一覧で場所を表示するボタンで種類の画面へ移り、押せないときは理由を出す（正常系）
  test.each([
    { name: "move", url: "/?tab=decisions&id=A-3", settings: {}, title: "一覧で場所を表示する", moved: true },
    { name: "hidden", url: "/?tab=decisions&id=A-3", settings: { display: { visible_kinds: ["decisions", "tasks"] } }, title: "表示しない種類のため、一覧で場所を表示できません。", moved: false },
    { name: "filtered", url: "/?tab=docs&f.status=%E5%AE%8C%E6%88%90&id=A-3", settings: {}, title: "絞り込みで一覧から除外されているため、一覧で場所を表示できません。", moved: false },
    { name: "full", url: "/?tab=decisions&id=A-3&full=1", settings: {}, title: null, moved: false },
  ])("detail_panel_when_locate ($name)", async ({ url, settings, title, moved }) => {
    // 準備
    useListOrderStore.getState().finishLocate();
    const requestLocate = vi.spyOn(useListOrderStore.getState(), "requestLocate");
    stubRecords({ decisions: [decision], docs: [{ id: "A-3", title: "場所の資料", status: "下書き" }], settings: { ...RECORDS.settings, ...settings } });
    renderRoute(url);
    await screen.findAllByText("場所の資料");
    const before = window.history.length;
    Element.prototype.scrollIntoView = vi.fn();
    const button = screen.queryByRole("button", { name: "一覧で場所を表示する" });
    const shownTitle = button?.getAttribute("data-tooltip") ?? null;
    // 実行
    if (button !== null) await userEvent.click(button);
    // 検証
    expect(shownTitle).toBe(title);
    if (moved) {
      await waitFor(() => { expect(new URLSearchParams(window.location.search).get("tab")).toBe("docs"); });
      expect(requestLocate).toHaveBeenCalledWith({ id: "A-3", tab: "docs" });
    } else {
      expect(new URLSearchParams(window.location.search).get("tab")).toBe(new URLSearchParams(url.slice(1)).get("tab"));
      expect(requestLocate).not.toHaveBeenCalled();
    }
    requestLocate.mockRestore();
    if (title !== null && !moved) expect(button).toHaveAttribute("aria-disabled", "true");
    expect(window.history.length).toBe(before);
  });

  // 別の箇所を続けて示すと、前の箇所のマーカーを削除する（正常系）
  test.each([
    { name: "markdown", html: false, path: "docs/A-1.md" },
    { name: "html", html: true, path: "docs/A-1.html" },
  ])("detail_panel_when_locations_switched ($name)", async ({ html, path }) => {
    // 準備
    const text = '<p id="p1" data-line="1" data-line-end="1" data-source-line="0">1 つ目の文</p><p id="p2" data-line="2" data-line-end="2" data-source-line="1">2 つ目の文</p>';
    Element.prototype.scrollIntoView = vi.fn();
    onTestFinished(() => { act(() => { showLocation({ target: "A-1", loc: null }); }); });
    stubRecords({ docs: [{ id: "A-1", title: "A-1の題", status: "下書き", body: path }], bodies: { [path]: text }, marked_bodies: html ? { [path]: text } : {} });
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    if (html) {
      // jsdom は srcdoc を読み込まないため、枠の文書へ本文を入れる
      const frame = await waitFor(() => {
        const found = panel.querySelector("iframe");
        expect(found?.hasAttribute("data-rendered")).toBe(true);
        return found;
      });
      if (frame?.contentDocument?.body !== undefined) frame.contentDocument.body.innerHTML = text;
    } else {
      await within(panel).findByText("1 つ目の文");
    }
    const hits = (): string[] => {
      const root: ParentNode | null | undefined = html ? panel.querySelector("iframe")?.contentDocument : panel;
      return [...(root?.querySelectorAll(html ? "[data-loc-hit]" : ".loc-hit") ?? [])].map((element) => element.id);
    };
    const show = (quote: string): void => { act(() => { showLocation({ target: "A-1", loc: { kind: "body", quote, prefix: "", suffix: "" } }); }); };
    // 実行・検証
    show("1 つ目の文");
    await waitFor(() => { expect(hits()).toEqual(["p1"]); });
    show("2 つ目の文");
    await waitFor(() => { expect(hits()).toEqual(["p2"]); });
  });

  // 一覧の行にフォーカスがある間の j は、移った先の行へフォーカスを移す（正常系）
  test.each([
    { name: "row", fromRow: true },
    { name: "panel", fromRow: false },
  ])("detail_panel_when_sibling_from_row ($name)", async ({ fromRow }) => {
    // 準備
    useListOrderStore.getState().finishLocate();
    Element.prototype.scrollIntoView = vi.fn();
    stubRecords({ decisions: ["D-1", "D-2", "D-3"].map((id) => ({ id, title: `${id}の題`, status: "未決定" })) });
    renderRoute("/?tab=decisions&view=table");
    const main = await screen.findByRole("main");
    const rowButton = (id: string): HTMLElement | null => main.querySelector(`button[data-id="${id}"]`);
    await waitFor(() => { expect(rowButton("D-2")).not.toBeNull(); });
    await userEvent.click(rowButton("D-2") ?? main);
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    act(() => { (fromRow ? rowButton("D-2") : within(panel).getByRole("button", { name: "全画面表示" }))?.focus(); });
    // 実行
    await userEvent.keyboard("j");
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("id")).toBe("D-3"); });
    if (fromRow) {
      await waitFor(() => expect(rowButton("D-3")).toHaveFocus());
    } else {
      await new Promise((resolve) => window.setTimeout(resolve, 100));
      expect(main).not.toContainElement(document.activeElement as HTMLElement);
      expect(useListOrderStore.getState().locating).toBeNull();
    }
  });

  // 別のページの前後の項目へ移ると、ページも書き換える（正常系）
  test.each([
    { name: "button", next: () => userEvent.click(screen.getByRole("button", { name: "一覧の次の項目" })), prev: () => userEvent.click(screen.getByRole("button", { name: "一覧の前の項目" })) },
    { name: "key", next: () => userEvent.keyboard("j"), prev: () => userEvent.keyboard("k") },
  ])("detail_panel_when_sibling_on_other_page ($name)", async ({ next, prev }) => {
    // 準備
    useListOrderStore.getState().finishLocate();
    Element.prototype.scrollIntoView = vi.fn();
    stubRecords({ research: Array.from({ length: 51 }, (_, at) => ({ id: `R-${String(at + 1)}`, title: `R-${String(at + 1)}の題`, status: "調査中" })) });
    renderRoute("/?tab=research&sort=id");
    const main = await screen.findByRole("main");
    await waitFor(() => { expect(main.querySelector('button[data-id="R-50"]')).not.toBeNull(); });
    await userEvent.click(main.querySelector<HTMLElement>('button[data-id="R-50"]') ?? main);
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const search = (): (string | null)[] => ["id", "page"].map((key) => new URLSearchParams(window.location.search).get(key));
    expect(panel).toHaveTextContent("50 / 51");
    const before = window.history.length;
    // 実行
    await next();
    // 検証
    await waitFor(() => { expect(search()).toEqual(["R-51", "2"]); });
    expect(window.history.length).toBe(before + 1);
    // 実行
    await prev();
    // 検証
    await waitFor(() => { expect(search()).toEqual(["R-50", null]); });
    expect(window.history.length).toBe(before + 2);
  });

  // フォーカスを移し終える前に続けて押しても、最後の項目の行へフォーカスを移す（正常系）
  test("detail_panel_when_sibling_from_row (twice)", async () => {
    // 準備
    useListOrderStore.getState().finishLocate();
    Element.prototype.scrollIntoView = vi.fn();
    stubRecords({ decisions: ["D-1", "D-2", "D-3"].map((id) => ({ id, title: `${id}の題`, status: "未決定" })) });
    renderRoute("/?tab=decisions&view=table");
    const main = await screen.findByRole("main");
    const rowButton = (id: string): HTMLElement | null => main.querySelector(`button[data-id="${id}"]`);
    await waitFor(() => { expect(rowButton("D-1")).not.toBeNull(); });
    await userEvent.click(rowButton("D-1") ?? main);
    await screen.findByRole("complementary", { name: /詳細/ });
    act(() => { rowButton("D-1")?.focus(); });
    const frames = holdFrames();
    // 実行
    await userEvent.keyboard("j");
    await waitFor(() => expect(rowButton("D-2")).toHaveAttribute("aria-current", "true"));
    await userEvent.keyboard("j");
    await waitFor(() => expect(rowButton("D-3")).toHaveAttribute("aria-current", "true"));
    act(() => { frames.release(); });
    // 検証
    await waitFor(() => expect(rowButton("D-3")).toHaveFocus());
    expect(useListOrderStore.getState().locating).toBeNull();
  });

  // 外部の資料の「一覧で場所を表示する」は「外部」タブへ移る（正常系）
  test("detail_panel_when_locate_external", async () => {
    // 準備
    useListOrderStore.getState().finishLocate();
    const requestLocate = vi.spyOn(useListOrderStore.getState(), "requestLocate");
    stubRecords({ decisions: [decision], docs: [{ id: "A-1", title: "作った資料", status: "下書き" }, { id: "A-2", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } }] });
    renderRoute("/?tab=decisions&id=A-2");
    await screen.findAllByText("外部の資料");
    Element.prototype.scrollIntoView = vi.fn();
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "一覧で場所を表示する" }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("tab")).toBe("external"); });
    expect(requestLocate).toHaveBeenCalledWith({ id: "A-2", tab: "external" });
    requestLocate.mockRestore();
  });

  // 外部の資料を開く・配信元につながらない外部の資料で再試行する（正常系）
  test.each([
    { name: "ok", status: "ok" as const, retry: false },
    { name: "unreachable", status: "unreachable" as const, retry: true },
  ])("detail_panel_when_external ($name)", async ({ status, retry }) => {
    // 準備
    let calls = 0;
    const state = { status, missing: null, body: status === "ok" ? "配信元の本文" : null, marked_body: null };
    server.use(
      http.get("*/api/records", () => {
        calls += 1;
        return HttpResponse.json({ ...RECORDS, docs: [{ id: "A-1", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } }], external_docs: { "A-1": state } });
      }),
    );
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await waitFor(() => expect(within(panel).getByText("外部")).toBeInTheDocument());
    const before = calls;
    // 実行（つながらない資料は再試行を押す）
    await (retry ? userEvent.click(within(panel).getByRole("button", { name: "再試行" })) : Promise.resolve());
    // 検証
    expect(within(panel).queryByRole("button", { name: "編集する" })).toBeNull();
    expect(panel.textContent.includes("配信元の本文")).toBe(!retry);
    await waitFor(() => { expect(calls - before).toBe(retry ? 1 : 0); });
  });

  // 「不採用」を、表示しているバージョンが決定済みの検討事項でだけ出す（正常系）
  test.each([
    { name: "open", status: "未決定", history: [], url: "/?tab=decisions&id=D-3", shown: false, was: null },
    { name: "decided", status: "決定済み", history: [], url: "/?tab=decisions&id=D-3", shown: true, was: null },
    { name: "diff", status: "決定済み", history: [{ seq: 2, status: "未決定" }], url: "/?tab=decisions&id=D-3&diff=V-2", shown: true, was: "（なし）" },
    { name: "diff_now_review", status: "要見直し", history: [{ seq: 3, status: "決定済み" }, { seq: 2, status: "未決定" }], url: "/?tab=decisions&id=D-3&diff=V-2", shown: true, was: "（なし）" },
  ])("detail_panel_when_rejected_option ($name)", async ({ status, history, url, shown, was }) => {
    // 準備（V-2 で案 A を採用した検討事項）
    const before = [{ key: "A", content: "案 A" }, { key: "B", content: "案 B", adopted: false }];
    stubRecords({
      decisions: [
        {
          id: "D-3",
          title: "D-3の題",
          status,
          options: [{ key: "A", content: "案 A", adopted: status !== "未決定" }, { key: "B", content: "案 B", adopted: false }],
          history: history.map((entry) => ({ seq: entry.seq, at: "2026-11-02T00:00:00+00:00", before: entry.seq === 2 ? { status: entry.status, options: before } : { status: entry.status }, body_diff: [] })),
        },
      ],
      changes: { ...changes, last_seq: 3, sets: changes.sets.map((set) => (set.id === "V-2" ? { ...set, changed: ["D-3"] } : set)) },
    });
    // 実行
    renderRoute(url);
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await within(panel).findByText("案 B");
    // 検証
    const badge = within(panel).queryByText("不採用");
    expect(badge !== null).toBe(shown);
    expect(badge?.closest(".df-kv")?.querySelector(".df-was")?.textContent.replace("前の値: ", "") ?? null).toBe(was);
  });

  const externalDoc = { id: "A-1", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } };
  const externalState = { status: "ok", missing: null, body: "配信元の本文", marked_body: null, body_format: "markdown", conversion_error: null };

  // 外部の資料の本文を取得できたときだけ直コミットの可否を取得し、修正できない理由を出す（正常系）
  test.each([
    { name: "reason", reply: { status: 200, body: { uncommittable: "r" } }, doc: externalDoc, state: externalState, embedded: false, note: "AI はこの資料を修正できません。r", requested: true },
    { name: "not_found", reply: { status: 404, body: { detail: "ありません" } }, doc: externalDoc, state: externalState, embedded: false, note: null, requested: true },
    { name: "missing", reply: { status: 200, body: { uncommittable: "r" } }, doc: externalDoc, state: { ...externalState, status: "missing", missing: "doc", body: null, body_format: null }, embedded: false, note: null, requested: false },
    { name: "body_doc", reply: { status: 200, body: { uncommittable: "r" } }, doc: { id: "A-1", title: "作った資料", status: "下書き", body: "docs/A-1.md" }, state: externalState, embedded: false, note: null, requested: false },
    { name: "embedded", reply: { status: 200, body: { uncommittable: "r" } }, doc: externalDoc, state: externalState, embedded: true, note: null, requested: false },
  ])("detail_panel_when_external_commit_check ($name)", async ({ reply, doc, state, embedded, note, requested }) => {
    // 準備
    const requests: string[] = [];
    const records = { docs: [doc], bodies: { "docs/A-1.md": "本文" }, external_docs: { "A-1": state } };
    stubRecords(records);
    server.use(
      http.get("*/api/external-docs/:id/commit-check", ({ params }) => {
        requests.push(String(params["id"]));
        return HttpResponse.json(reply.body, { status: reply.status });
      }),
    );
    const data = document.createElement("script");
    data.type = "application/json";
    data.id = "mindmap-data";
    data.textContent = embedded ? JSON.stringify({ ...RECORDS, ...records }) : "";
    document.body.append(data);
    resetEmbeddedDataForTest();
    onTestFinished(() => {
      data.remove();
      resetEmbeddedDataForTest();
    });
    // 実行
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await within(panel).findByRole("heading", { level: 2, name: doc.title });
    // 検証
    await waitFor(() => { expect(requests.length > 0).toBe(requested); });
    await waitFor(() => { expect(within(panel).queryByRole("note")?.textContent ?? null).toBe(note); });
    expect(requests.every((id) => id === "A-1")).toBe(true);
  });

  // 開いたまま表示の設定のセクションの折りたたみを変えると、本文を描き直す（正常系）
  test("detail_panel_when_section_fold_changed", async () => {
    // 準備
    await stubMdmarkRender();
    stubRecords({ docs: [{ id: "A-1", title: "A-1の題", doc_type: "図", status: "下書き", body: "docs/A-1.md" }], bodies: { "docs/A-1.md": "## 記録\n\n記録の段落\n" } });
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await within(panel).findByRole("button", { name: "記録を開閉" });
    // 実行（オフにする）
    act(() => { writePrefs({ sectionFold: false }); });
    // 検証
    await waitFor(() => { expect(within(panel).queryByRole("button", { name: "記録を開閉" })).not.toBeInTheDocument(); });
    expect(within(panel).getByText("記録の段落")).toBeInTheDocument();
    // 実行（オンに戻す）
    act(() => { writePrefs({ sectionFold: null }); });
    // 検証
    expect(await within(panel).findByRole("button", { name: "記録を開閉" })).toBeInTheDocument();
  });

  // 取得し直している間は前の理由を出したままにし、応答の後に消す（正常系）
  test("detail_panel_when_external_commit_check (refetch)", async () => {
    // 準備（2 回目の応答を合図まで待たせる）
    let releaseSecond: () => void = () => undefined;
    const second = new Promise<void>((resolve) => { releaseSecond = resolve; });
    let requests = 0;
    stubRecords({ docs: [externalDoc], external_docs: { "A-1": externalState } });
    server.use(
      http.get("*/api/external-docs/:id/commit-check", async () => {
        requests += 1;
        if (requests === 1) return HttpResponse.json({ uncommittable: "r" });
        await second;
        return HttpResponse.json({ uncommittable: null });
      }),
    );
    const { queryClient } = renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await within(panel).findByRole("note");
    // 実行
    const refetched = invalidatePreview(queryClient);
    await waitFor(() => { expect(requests).toBe(2); });
    // 検証
    expect(within(panel).getByRole("note")).toHaveTextContent("AI はこの資料を修正できません。r");
    releaseSecond();
    await refetched;
    await waitFor(() => { expect(within(panel).queryByRole("note")).not.toBeInTheDocument(); });
  });
});
