import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSearch } from "@tanstack/react-router";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { DetailPanel } from "@/features/detail/detail-panel/detail-panel";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { usePanelWidthStore } from "@/shared/stores/panel-width-store";
import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter, renderRoute } from "@/testing/render";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const decision = {
  id: "D-1",
  title: "D-1の題",
  status: "未決定",
  body: "docs/D-1.md",
  options: [{ key: "A", content: "案 A" }],
  history: [{ seq: 2, at: "2026-11-02T00:00:00+00:00", before: {}, body_diff: [{ line: 1, now: ["今の行"], before: ["前の行"] }] }],
};
const changes = { last_seq: 2, sets: [{ id: "V-2", at: "2026-11-02T00:00:00+00:00", summary: "2 回目", until_seq: 2, added: [], changed: ["D-1"] }, { id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 1, added: [], changed: [] }], pending: { added: [], changed: [] } };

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
    await userEvent.click(within(panel).getByRole("tab", { name: "関連" }));
    expect(panel).toHaveTextContent("D-2の題");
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

  // 本文のスクロール位置へ戻す（正常系）
  test("detail_panel_when_body_scroll_saved", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    sessionStorage.setItem("mindmap-body-scroll", '{"D-1":80}');
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const body = panel.querySelector<HTMLElement>(".panel-body");
    // 検証
    await waitFor(() => expect(body?.scrollTop).toBe(80));
    sessionStorage.clear();
  });

  // ワークスペースごとのキーに残した幅で開く（正常系）
  test("detail_panel_when_width_saved", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    // 880px が上限（表示の幅 − 400）に収まる表示の幅
    window.innerWidth = 1440;
    sessionStorage.setItem("mindmap-panel-width:mindstella-x-1", "880");
    sessionStorage.setItem("mindmap-panel-width", "1000");
    // 実行
    renderRoute("/w/mindstella-x-1/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 検証
    expect(panel.style.width).toBe("880px");
    sessionStorage.clear();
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
    const scroller = within(panel).getByRole("region", { name: "詳細の本文" });
    expect(scroller).not.toContainElement(input);
    await userEvent.click(within(panel).getByRole("tab", { name: /^コメント/ }));
    expect(scroller).toContainElement(within(panel).getByRole("heading", { name: "レビュー中のコメント" }));
  });
  // 見出しのコメントの一覧のボタンで、その項目で絞ったコメントの一覧を開く（正常系）
  test("detail_panel_when_comments_button", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    const { unmount } = renderRoute("/?id=D-1&panel=comments&thread=TH-1&tstatus=all");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const before = window.history.length;
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "D-1 のコメントの一覧を開く" }));
    // 検証
    await waitFor(() => expect(window.location.search).toContain("ttarget=D-1"));
    expect(window.location.search).toContain("panel=comments");
    expect(window.location.search).toContain("tstatus=all");
    expect(window.location.search).not.toContain("thread=");
    expect(window.history.length).toBe(before);
    // 全画面にはボタンが無い
    unmount();
    renderRoute("/?id=D-1&full=1");
    await waitFor(() => expect(document.body).toHaveTextContent("D-1の題"));
    expect(screen.queryByRole("button", { name: "D-1 のコメントの一覧を開く" })).toBeNull();
  });
  // タブで関連とコメントへ切り替え、項目を移ると本文に戻る（正常系）
  test("detail_panel_when_tabs", async () => {
    // 準備
    stubRecords({ decisions: [decision, { id: "D-2", title: "D-2の題", status: "未決定", related: [{ to: "D-1", type: "see_also" }] }], bodies: { "docs/D-1.md": "本文の文" } });
    renderRoute("/?tab=decisions&id=D-2");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 実行
    await userEvent.click(within(panel).getByRole("tab", { name: "関連" }));
    // 検証
    expect(within(panel).getByRole("heading", { name: "関連する項目" })).toBeInTheDocument();
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: /D-1/ }));
    // 検証
    await waitFor(() => expect(panel).toHaveTextContent("D-1の題"));
    expect(within(panel).getByRole("tab", { name: "本文" })).toHaveAttribute("aria-selected", "true");
  });

  // 目次から見出しへ移る（正常系）
  test("detail_panel_when_toc", async () => {
    // 準備
    stubRecords({ decisions: [{ ...decision, history: [] }], bodies: { "docs/D-1.md": "# 目的\n\n本文\n\n## 保存先\n\n本文" } });
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await userEvent.click(within(panel).getByRole("tab", { name: "関連" }));
    const before = window.history.length;
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "本文の目次" }));
    await userEvent.click(screen.getByRole("button", { name: "保存先" }));
    // 検証
    expect(within(panel).getByRole("tab", { name: "本文" })).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(new URLSearchParams(window.location.search).get("h")).toBe("保存先"));
    expect(window.history.length).toBe(before);
  });

  // 上限は表示の幅の 4/5 で、左のパネルの幅によらない（正常系）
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
    expect(separator).toHaveAttribute("aria-valuemax", "1152");
    await waitFor(() => expect(panel.style.width).toBe("1152px"));
    usePanelWidthStore.setState({ leftWidth: null, detailWidth: null });
    sessionStorage.clear();
  });

  // 窓の幅を狭めると上限と幅が追従する（正常系）
  test("detail_panel_when_viewport_resized", async () => {
    // 準備
    stubRecords({ decisions: [decision], bodies: { "docs/D-1.md": "本文" } });
    window.innerWidth = 1440;
    usePanelWidthStore.setState({ detailWidth: 900 });
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const separator = within(panel).getByRole("separator", { name: "詳細パネルの幅" });
    expect(panel.style.width).toBe("900px");
    // 実行
    act(() => {
      window.innerWidth = 1100;
      window.dispatchEvent(new Event("resize"));
    });
    // 検証
    await waitFor(() => expect(separator).toHaveAttribute("aria-valuemax", "880"));
    expect(panel.style.width).toBe("880px");
    usePanelWidthStore.setState({ leftWidth: null, detailWidth: null });
    sessionStorage.clear();
  });

  // 左のパネルと重なる間は、最後に操作した側を前に出す（正常系）
  test.each([
    { name: "開いた直後", overlapsLeft: true, operate: (): Promise<void> => Promise.resolve(), expected: "lg:z-35" },
    {
      name: "左のパネルを前に出した",
      overlapsLeft: true,
      operate: (): Promise<void> => {
        act(() => usePanelFrontStore.getState().bringToFront("left"));
        return Promise.resolve();
      },
      expected: "lg:z-30",
    },
    {
      name: "本文を押した",
      overlapsLeft: true,
      operate: async (): Promise<void> => {
        act(() => usePanelFrontStore.getState().bringToFront("left"));
        fireEvent.pointerDown(await screen.findByText("D-1の本文"));
      },
      expected: "lg:z-35",
    },
    {
      name: "関係する項目へ移った",
      overlapsLeft: true,
      operate: async (): Promise<void> => {
        act(() => usePanelFrontStore.getState().bringToFront("left"));
        const panel = screen.getByRole("complementary", { name: /詳細/ });
        await userEvent.click(within(panel).getByRole("tab", { name: "関連" }));
        act(() => usePanelFrontStore.getState().bringToFront("left"));
        await userEvent.click(within(panel).getByRole("link", { name: /D-8/ }));
      },
      expected: "lg:z-35",
    },
    { name: "重ならない", overlapsLeft: false, operate: (): Promise<void> => Promise.resolve(), expected: null },
  ])("detail_panel_front_when_operated: $name", async ({ overlapsLeft, operate, expected }) => {
    // 準備
    window.innerWidth = 1440;
    const linked = { ...decision, related: [{ to: "D-8", type: "depends_on" }] };
    const target = { id: "D-8", title: "D-8の題", status: "未決定" };
    const data = { ...RECORDS, decisions: [linked, target], bodies: { "docs/D-1.md": "D-1の本文" } } as unknown as MindmapData;
    stubRecords({ decisions: [linked, target], bodies: { "docs/D-1.md": "D-1の本文" } });
    server.use(http.get("*/api/transcription", () => HttpResponse.json({ available: false, reason: null, detail: null, presets: [], action: "send", preset: null })));
    const Harness = () => {
      const search = useSearch({ strict: false });
      return <DetailPanel id={search.id ?? "D-1"} index={buildIndex(data)} overlapsLeft={overlapsLeft} />;
    };
    await renderInPreviewRouter("/?tab=decisions&id=D-1", <Harness />);
    await screen.findByRole("complementary", { name: /詳細/ });
    // 実行
    await operate();
    // 検証
    const panel = screen.getByRole("complementary", { name: /詳細/ });
    await waitFor(() => {
      if (expected === null) {
        expect(panel).not.toHaveClass("lg:z-35");
        expect(panel).not.toHaveClass("lg:z-30");
      } else {
        expect(panel).toHaveClass(expected);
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
    server.use(http.get("*/api/transcription", () => HttpResponse.json({ available: false, reason: null, detail: null, presets: [], action: "send", preset: null })));
    // 実行
    await renderInPreviewRouter("/?tab=decisions&id=D-1", <DetailPanel id="D-1" index={buildIndex(data)} raised={raised} />);
    // 検証
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    if (expected) expect(panel).toHaveAttribute("data-raised");
    else expect(panel).not.toHaveAttribute("data-raised");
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
    // 実行（案 A を選んで確定する）
    await user.click(within(panel).getByRole("button", { name: "案 A を選ぶ" }));
    await user.click(within(panel).getByRole("button", { name: "この案を選ぶ" }));
    // 実行（案 B を選び直す）
    await user.click(await within(panel).findByRole("button", { name: "案 B を選ぶ" }));
    await user.click(within(panel).getByRole("button", { name: "この案を選ぶ" }));
    // 実行（選択を取り消す）
    await user.click(await within(panel).findByRole("button", { name: "選択を取り消す" }));
    // 検証
    await waitFor(() =>
      expect(calls).toEqual([
        { method: "POST", path: "/api/comments", body: { target: "D-1", choice: { key: "A" } } },
        { method: "PATCH", path: "/api/comments/C-1", body: { choice: { key: "B" }, body: null } },
        { method: "DELETE", path: "/api/comments/C-1", body: null },
      ]),
    );
  });

  // 記録の利用者の選択を送信済みで出し、決定済みと差分の表示では選ぶ操作を出さない（正常系）
  test.each([
    { name: "user_choice", url: "/?tab=decisions&id=D-1", sent: true },
    { name: "decided", url: "/?tab=decisions&id=D-2", sent: false },
    { name: "diff", url: "/?tab=decisions&id=D-1&diff=V-2", sent: false },
  ])("detail_panel_when_user_choice ($name)", async ({ url, sent }) => {
    // 準備
    const options = [{ key: "A", content: "案 A" }, { key: "B", content: "案 B" }];
    stubRecords({
      decisions: [
        { ...decision, options, user_choice: { key: "B", at: "2026-11-03T00:00:00+00:00" } },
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
    if (sent) {
      expect(within(panel).getByText("（送信済み）")).toBeInTheDocument();
      expect(within(panel).getByText("選択済み").closest("span")).not.toHaveClass("border-dashed");
    }
    expect(within(panel).queryByRole("button", { name: "この案を選ぶ" })).not.toBeInTheDocument();
    if (!sent) expect(within(panel).queryByRole("button", { name: /^案 [AB] を選ぶ$/ })).not.toBeInTheDocument();
  });
});
