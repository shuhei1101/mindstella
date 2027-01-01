import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { DetailReviewComments } from "@/shared/components/detail-comments";
import { FRAME_SELECTION_EVENT } from "@/shared/core/html-frame";
import { buildIndex } from "@/shared/core/records";
import { readVoiceState, resetVoiceStore } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

// 「レビューに追加」の後のフォーカスの移動先（テストごとに書き換える）
const focusTarget = vi.hoisted((): { current: "input" | "submit" } => ({ current: "input" }));
vi.mock("@/shared/stores/prefs-store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/stores/prefs-store")>()),
  useFocusAfterAddTarget: () => focusTarget.current,
}));

const doc = { id: "A-1", title: "A-1の題", status: "下書き", body: "docs/A-1.md" };

/** 文字を選び、選択の終わりを送る */
const select = (node: Node): void => {
  const range = document.createRange();
  range.selectNodeContents(node);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  node.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
};

/** 要素を包む `<mdmark-comments>` から、選んだ箇所を送る（mdmark のコメントのボタンの押下） */
const quote = ({ node, detail }: { node: Element; detail: { quote: string; prefix: string; suffix: string } }): void => {
  const scope = node.closest("mdmark-comments");
  if (scope === null) throw new Error("mdmark-comments がありません");
  act(() => {
    scope.dispatchEvent(new CustomEvent("mdmark-comment-quote", { detail, bubbles: true, composed: true }));
  });
};

/** 要素を包む `<mdmark-comments>` から、選んだ箇所のボタンの押下を送る */
const selectionAction = ({ node, detail }: { node: Element; detail: { id: string; quote: string; prefix: string; suffix: string } }): void => {
  const scope = node.closest("mdmark-comments");
  if (scope === null) throw new Error("mdmark-comments がありません");
  act(() => {
    scope.dispatchEvent(new CustomEvent("mdmark-selection-action", { detail, bubbles: true, composed: true }));
  });
};

/** URL の検索の言葉 */
const searchParams = (): { search: string | null; q: string | null } => {
  const params = new URLSearchParams(window.location.search);
  return { search: params.get("search"), q: params.get("q") };
};

afterEach(() => {
  focusTarget.current = "input";
  localStorage.clear();
  resetVoiceStore();
  removeFakeWakeLock();
});

describe("DetailComments", () => {
  // HTML の本文の枠からの通知で起点を出し、押すと箇所を添える（正常系）
  test("detail_comments_when_frame_selection", async () => {
    // 準備
    const html = { ...doc, body: "docs/A-1.html" };
    stubRecords({ docs: [html], bodies: { "docs/A-1.html": "<p>一行目</p>" }, marked_bodies: { "docs/A-1.html": "<p>一行目</p>" } });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const frame = await waitFor(() => {
      const found = panel.querySelector("iframe");
      if (found === null) throw new Error("枠がありません");
      return found;
    });
    const notify = ({ target, quote }: { target: Element; quote: string | null }): void => {
      const detail = quote === null ? null : { loc: { kind: "body", quote, prefix: "", suffix: "" }, rects: { first: new DOMRect(), last: new DOMRect() } };
      act(() => { target.dispatchEvent(new CustomEvent(FRAME_SELECTION_EVENT, { detail, bubbles: true })); });
    };
    const pill = (): HTMLElement | null => screen.queryByRole("button", { name: "選んだ箇所にコメント" });
    // 実行・検証（本文のスクロール領域の外からの通知では出さない）
    notify({ target: document.body, quote: "一行目" });
    expect(pill()).toBeNull();
    // 実行・検証（選択を空にすると消える）
    notify({ target: frame, quote: "一行目" });
    expect(pill()).toBeInTheDocument();
    notify({ target: frame, quote: null });
    expect(pill()).toBeNull();
    // 実行・検証（押すと箇所を添えて入力欄へ移る）
    notify({ target: frame, quote: "一行目" });
    await userEvent.click(screen.getByRole("button", { name: "選んだ箇所にコメント" }));
    expect(pill()).toBeNull();
    expect(within(panel).getByRole("textbox", { name: "A-1 へのコメント" })).toHaveFocus();
    expect(panel.querySelector("blockquote")).toHaveTextContent("一行目");
  });

  // 本文の `<mdmark-comments>` で選んだ箇所を添えて溜める（正常系）
  test("detail_comments", async () => {
    // 準備
    stubRecords({ docs: [doc], bodies: { "docs/A-1.md": "<p>一行目</p><p>二行目</p><p>三行目</p>" } });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    const bodies: unknown[] = [];
    server.use(
      http.post("/api/comments", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "C-1", created: "2026-11-01T00:00:00+00:00", count: 1 }, { status: 201 });
      }),
    );
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const line = await within(panel).findByText("二行目");
    // 実行
    quote({ node: line, detail: { quote: "二行目", prefix: "一行目", suffix: "三行目" } });
    await userEvent.type(within(panel).getByRole("textbox", { name: /A-1 へのコメント/ }), "ここを直す");
    await userEvent.click(within(panel).getByRole("button", { name: /レビューに追加/ }));
    // 検証
    await waitFor(() => { expect(bodies).toHaveLength(1); });
    expect(bodies[0]).toMatchObject({ target: "A-1", loc: { kind: "body", quote: "二行目", prefix: "一行目", suffix: "三行目" }, body: "ここを直す" });
  });

  // 値の `<mdmark-comments>` で選んだ箇所は、値のキーを添える（正常系）
  test("detail_comments_when_value_quote", async () => {
    // 準備
    stubRecords({ tasks: [{ id: "T-1", title: "T-1の題", status: "未着手", reason: "理由の文" }] });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    const bodies: unknown[] = [];
    server.use(
      http.post("/api/comments", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "C-1", created: "2026-11-01T00:00:00+00:00", count: 1 }, { status: 201 });
      }),
    );
    renderRoute("/?tab=tasks&id=T-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 実行
    await waitFor(() => { expect(within(panel).getByText("理由の文").closest("mdmark-comments")).not.toBeNull(); });
    quote({ node: within(panel).getByText("理由の文"), detail: { quote: "理由", prefix: "", suffix: "の文" } });
    await userEvent.type(within(panel).getByRole("textbox", { name: /T-1 へのコメント/ }), "ここを直す");
    await userEvent.click(within(panel).getByRole("button", { name: /レビューに追加/ }));
    // 検証
    await waitFor(() => { expect(bodies).toHaveLength(1); });
    expect(bodies[0]).toMatchObject({ target: "T-1", loc: { kind: "value", key: "reason", quote: "理由", prefix: "", suffix: "の文" } });
  });

  // `<mdmark-comments>` の中の選択では、選んだ箇所の起点を出さない（正常系）
  test("detail_comments_when_selection_in_comments", async () => {
    // 準備
    stubRecords({ docs: [doc], bodies: { "docs/A-1.md": "<p>一行目</p><p>二行目</p>" } });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 実行（本文の 2 行目を選ぶ）
    select(await within(panel).findByText("二行目"));
    // 検証
    await waitFor(() => { expect(screen.queryByRole("button", { name: "選んだ箇所にコメント" })).toBeNull(); });
  });

  // `<mdmark-comments>` の外の題名の選択で起点を出し、入力欄の中の選択では出さない（正常系）
  test("detail_comments_when_outside_scroller", async () => {
    // 準備
    stubRecords({ docs: [doc], bodies: { "docs/A-1.md": "<p>一行目</p><p>二行目</p>" } });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [{ target: "A-1", loc: null, thread: null, body: "下書き" }] })));
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const input = await within(panel).findByRole("textbox", { name: /A-1 へのコメント/ });
    // 実行（題名を選ぶ）
    select(within(panel).getByRole("heading", { name: "A-1の題" }));
    // 検証
    expect(within(panel).getByRole("region", { name: "詳細の本文" })).not.toContainElement(input);
    expect(await screen.findByRole("button", { name: "選んだ箇所にコメント" })).toBeInTheDocument();
    // 実行（入力欄の中の文字を選ぶ）
    select(input);
    // 検証
    await waitFor(() => { expect(screen.queryByRole("button", { name: "選んだ箇所にコメント" })).toBeNull(); });
  });

  // 選んだ文字列で全体の検索を開く（正常系）
  test.each([
    { name: "one_line", title: "案 A", q: "案 A" },
    { name: "multiline", title: "保存先の\n決め方", q: "保存先の 決め方" },
  ])("detail_comments_when_search: $name", async ({ title, q }) => {
    // 準備
    stubRecords({ docs: [{ ...doc, title }], bodies: { "docs/A-1.md": "<p>一行目</p>" } });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await within(panel).findByRole("textbox", { name: /A-1 へのコメント/ });
    select(within(panel).getByRole("heading", { name: title }));
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "選んだ文字列で検索" }));
    // 検証
    await waitFor(() => { expect(searchParams()).toEqual({ search: "1", q }); });
    expect(screen.queryByRole("group", { name: "選んだ箇所の操作" })).toBeNull();
    expect(panel.querySelector("blockquote")).toBeNull();
  });

  // Markdown の本文の検索のボタンで全体の検索を開く（正常系）
  test.each([
    { name: "search", id: "search", selected: "案 A", expected: { search: "1", q: "案 A" } },
    { name: "multiline", id: "search", selected: " 保存先の\n決め方 ", expected: { search: "1", q: "保存先の 決め方" } },
    { name: "other", id: "other", selected: "案 A", expected: { search: null, q: null } },
  ])("detail_comments_when_mdmark_search: $name", async ({ id, selected, expected }) => {
    // 準備
    stubRecords({ docs: [doc], bodies: { "docs/A-1.md": "<p>一行目</p><p>二行目</p>" } });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const line = await within(panel).findByText("二行目");
    // 実行
    selectionAction({ node: line, detail: { id, quote: selected, prefix: "", suffix: "" } });
    // 検証
    await waitFor(() => { expect(searchParams()).toEqual(expected); });
    expect(panel.querySelector("blockquote")).toBeNull();
  });

  // 開閉を覚え、起点で開く（正常系）
  test("detail_comments_when_toggle_open", async () => {
    // 準備
    const other = { id: "A-2", title: "A-2の題", status: "下書き", body: "docs/A-2.md" };
    stubRecords({
      docs: [doc, other],
      bodies: { "docs/A-1.md": "<p>一行目</p><p>二行目</p>", "docs/A-2.md": "本文" },
    });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    renderRoute("/?tab=docs&id=A-1");
    // 履歴を進めて別の項目を開く（ルーターは popstate で URL を再読み込みする）
    const open = (id: string): void => {
      window.history.pushState(null, "", `/?tab=docs&id=${id}`);
      window.dispatchEvent(new PopStateEvent("popstate"));
    };
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    // 実行（閉じてから別の項目へ移る）
    await userEvent.click(await within(panel).findByRole("button", { name: "コメントの入力を閉じる" }));
    open("A-2");
    // 検証
    const stored = (): unknown => (JSON.parse(localStorage.getItem("mindmap-preview") ?? "{}") as Record<string, unknown>)["commentFormClosed"];
    expect(stored()).toBe(true);
    await within(panel).findByRole("heading", { name: "A-2の題" });
    expect(within(panel).queryByRole("textbox", { name: /A-2 へのコメント/ })).toBeNull();
    expect(within(panel).getByRole("button", { name: "コメントの入力を開く" })).toBeInTheDocument();
    // 実行（閉じたまま A-1 の本文を選んで起点を押す）
    open("A-1");
    quote({ node: await within(panel).findByText("二行目"), detail: { quote: "二行目", prefix: "一行目", suffix: "" } });
    // 検証
    await waitFor(() => { expect(stored() ?? null).toBeNull(); });
    expect(within(panel).getByRole("textbox", { name: /A-1 へのコメント/ })).toHaveFocus();
  });

  // 音声で項目へのコメントをレビュー中に溜める（正常系）
  test.each([
    { name: "no_loc", withLoc: false, target: "input" as const, focuses: 1 },
    { name: "with_loc", withLoc: true, target: "input" as const, focuses: 1 },
    { name: "submit", withLoc: false, target: "submit" as const, focuses: 0 },
  ])("detail_comments_when_voice ($name)", async ({ withLoc, target, focuses }) => {
    // 準備
    focusTarget.current = target;
    installFakeMedia();
    installFakeWakeLock();
    stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", body: "docs/D-1.md" }], bodies: { "docs/D-1.md": "一行目" } });
    const added: unknown[] = [];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
      http.put("/api/drafts", () => HttpResponse.json({ ok: true })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
      http.post("/api/comments", async ({ request }) => {
        added.push(await request.json());
        return HttpResponse.json({ id: "C-3", created: "2026-11-09T00:00:00+00:00", count: 3 }, { status: 201 });
      }),
    );
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const text = await within(panel).findByText("一行目");
    if (withLoc) quote({ node: text, detail: { quote: "一行目", prefix: "", suffix: "" } });
    await userEvent.click(await within(panel).findByRole("button", { name: "音声で入力" }));
    await within(panel).findByRole("button", { name: "挿入" });
    const focused = vi.fn();
    within(panel).getByRole("textbox", { hidden: true }).addEventListener("focus", focused);
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "レビューに追加" }));
    // 検証
    expect(await within(panel).findByText("レビューに追加しました（レビュー中 3 件）。")).toBeInTheDocument();
    const field = within(panel).getByRole("textbox", { name: /D-1 へのコメント/ });
    expect(added).toHaveLength(1);
    expect(added[0]).toMatchObject({ target: "D-1", loc: withLoc ? { quote: "一行目" } : null, body: "案 A にする" });
    expect(field).toHaveValue("");
    expect(within(panel).queryByRole("button", { name: "箇所を解除" })).toBeNull();
    await waitFor(() => expect(target === "submit" ? within(panel).getByRole("button", { name: "レビューに追加" }) : field).toHaveFocus());
    expect(focused).toHaveBeenCalledTimes(focuses);
    removeFakeMedia();
  });

  // 録音中に項目を移っても続け、「挿入」で終えたら溜めない（正常系）
  test("detail_comments_when_voice_inserted", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    stubRecords({
      decisions: [
        { id: "D-1", title: "D-1の題", status: "未決定" },
        { id: "D-2", title: "D-2の題", status: "未決定" },
      ],
    });
    const delivered = vi.fn();
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
      http.post("/api/comments", () => {
        delivered("comments");
        return HttpResponse.json({ id: "C-1", created: "2026-11-14T00:00:00+00:00", count: 1 }, { status: 201 });
      }),
    );
    const view = renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await userEvent.click(await within(panel).findByRole("button", { name: "音声で入力" }));
    // 実行
    view.unmount();
    renderRoute("/?tab=decisions&id=D-2");
    const other = await screen.findByRole("complementary", { name: /詳細/ });
    const otherMic = await within(other).findByRole("button", { name: "音声で入力" });
    const otherDisabled = otherMic.getAttribute("aria-disabled");
    await userEvent.click(screen.getByRole("button", { name: /^音声入力中（D-1 へのコメント）/ }));
    const back = await screen.findByRole("complementary", { name: /詳細/ });
    const insert = await within(back).findByRole("button", { name: "挿入" });
    const waves = back.querySelectorAll('[data-part="voice-wave"]').length;
    await userEvent.click(insert);
    // 検証
    expect(otherDisabled).toBe("true");
    expect(waves).toBe(1);
    expect(await within(back).findByText("文字起こしの結果を挿入しました。")).toBeInTheDocument();
    expect(within(back).getByRole("textbox", { name: /D-1 へのコメント/ })).toHaveValue("案 A にする");
    expect(delivered).not.toHaveBeenCalled();
    removeFakeMedia();
  });

  // 溜めた後のフォーカスを移動先に従わせる（正常系）
  test.each([
    { name: "input", target: "input" as const, body: "ここを直す", expected: "input" },
    { name: "submit", target: "submit" as const, body: "ここを直す", expected: "submit" },
    { name: "submit_when_empty", target: "submit" as const, body: "   ", expected: "input" },
  ])("detail_comments_when_focus_after_add ($name)", async ({ target, body, expected }) => {
    // 準備
    focusTarget.current = target;
    stubRecords({ docs: [doc], bodies: { "docs/A-1.md": "本文" } });
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    server.use(http.post("/api/comments", () => HttpResponse.json({ id: "C-1", created: "2026-11-01T00:00:00+00:00", count: 1 }, { status: 201 })));
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const field = await within(panel).findByRole("textbox", { name: /A-1 へのコメント/ });
    // 実行（入力欄へ戻すかを確認するときはボタンを押し、戻さないかを確認するときは入力欄で Ctrl+Enter を押す）
    await userEvent.type(field, body);
    if (expected === "submit") await userEvent.keyboard("{Control>}{Enter}{/Control}");
    else await userEvent.click(within(panel).getByRole("button", { name: /レビューに追加/ }));
    // 検証
    if (expected === "submit") {
      await waitFor(() => expect(within(panel).getByRole("button", { name: "レビューに追加" })).toHaveFocus());
    } else {
      await waitFor(() => expect(within(panel).getByRole("textbox", { name: /A-1 へのコメント/ })).toHaveFocus());
    }
  });
});

describe("DetailReviewComments", () => {
  // 並びを切り替える（正常系）
  test("detail_review_comments_when_order", async () => {
    // 準備
    stubRecords({ docs: [doc], bodies: { "docs/A-1.md": "本文" } });
    server.use(
      http.get("/api/comments", () =>
        HttpResponse.json({
          items: [
            { id: "C-1", target: "A-1", target_title: "A-1の題", loc: null, thread: null, body: "古い", created: "2026-11-01T00:00:00+00:00" },
            { id: "C-2", target: "A-1", target_title: "A-1の題", loc: null, thread: null, body: "新しい", created: "2026-11-01T00:01:00+00:00" },
          ],
          drafts: [],
        }),
      ),
    );
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await userEvent.click(within(await within(panel).findByRole("group", { name: "詳細の表示" })).getByRole("button", { name: /^コメント/ }));
    // 実行
    await userEvent.click(await within(panel).findByRole("button", { name: "コメントの並び: 新しい順" }));
    // 検証
    const bodiesInOrder = within(panel).getAllByText(/^(古い|新しい)$/).map((element) => element.textContent);
    expect(bodiesInOrder).toEqual(["古い", "新しい"]);
    expect((JSON.parse(localStorage.getItem("mindmap-preview") ?? "{}") as Record<string, unknown>)["reviewOrder"]).toBe("oldest");
  });

  // 本文の項目の ID とまとまりのリンクを押すと、その ID を使用する側へ通知する（正常系）
  test("detail_review_comments_when_link", async () => {
    // 準備
    server.use(
      http.get("/api/comments", () =>
        HttpResponse.json({ items: [{ id: "C-1", target: "D-1", loc: null, thread: null, body: '<p>T-1 と <a href="#diff=CS-1">前回の変更</a> を確認</p>', created: "2026-11-01T00:00:00+00:00" }], drafts: [] }),
      ),
    );
    const onOpenItem = vi.fn();
    const onOpenChangeSet = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DetailReviewComments
          id="D-1"
          view="panel"
          index={buildIndex(RECORDS)}
          titles={(id) => (id === "T-1" ? "タスクの題" : null)}
          changeSets={(id) => (id === "CS-1" ? "前回の変更の説明" : null)}
          onOpenItem={onOpenItem}
          onOpenChangeSet={onOpenChangeSet}
        />
      </QueryClientProvider>,
    );
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "T-1" }));
    await userEvent.click(screen.getByRole("link", { name: "前回の変更" }));
    // 検証
    expect(onOpenItem).toHaveBeenCalledExactlyOnceWith("T-1");
    expect(onOpenChangeSet).toHaveBeenCalledExactlyOnceWith("CS-1");
  });

  // 案の選択はレビュー中のコメントの一覧に出さない（正常系）
  test("detail_comments_when_choice", async () => {
    // 準備
    stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", options: [{ key: "A", content: "案 A" }, { key: "B", content: "案 B" }] }] });
    server.use(
      http.get("/api/comments", () =>
        HttpResponse.json({
          items: [
            { id: "C-1", target: "D-1", target_title: "D-1の題", loc: null, thread: null, body: "D-1 への意見", created: "2026-11-01T00:00:00+00:00" },
            { id: "C-2", target: "D-1", target_title: "D-1の題", loc: null, thread: null, body: null, choice: { key: "B" }, created: "2026-11-01T00:01:00+00:00" },
          ],
          drafts: [],
        }),
      ),
    );
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await userEvent.click(within(await within(panel).findByRole("group", { name: "詳細の表示" })).getByRole("button", { name: /^コメント/ }));
    // 実行
    const section = (await within(panel).findByRole("heading", { name: "レビュー中のコメント" })).closest("section");
    if (section === null) throw new Error("レビュー中のコメントのセクションがありません");
    // 検証
    expect(within(section).getAllByRole("listitem")).toHaveLength(1);
    // 本文の項目の ID はリンクになるので、文字列はセクションの中身で確認する
    expect(section).toHaveTextContent("D-1 への意見");
  });

  // 削除して元に戻す（正常系）
  test("detail_review_comments_when_remove", async () => {
    // 準備
    stubRecords({ docs: [doc], bodies: { "docs/A-1.md": "本文" } });
    const item = { id: "C-1", target: "A-1", target_title: "A-1の題", loc: null, thread: null, body: "直す", created: "2026-11-01T00:00:00+00:00" };
    let items = [item];
    const removed: string[] = [];
    const added: unknown[] = [];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.delete("/api/comments/:id", ({ params }) => {
        removed.push(String(params["id"]));
        items = [];
        return HttpResponse.json({ ...item, count: 0 });
      }),
      http.post("/api/comments", async ({ request }) => {
        added.push(await request.json());
        items = [item];
        return HttpResponse.json({ id: "C-1", created: item.created, count: 1 }, { status: 201 });
      }),
    );
    renderRoute("/?tab=docs&id=A-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await userEvent.click(within(await within(panel).findByRole("group", { name: "詳細の表示" })).getByRole("button", { name: /^コメント/ }));
    // 実行
    await userEvent.click(await within(panel).findByRole("button", { name: /を削除$/ }));
    // 検証
    await waitFor(() => { expect(removed).toEqual(["C-1"]); });
    expect(await within(panel).findByText("コメントを削除しました。")).toBeInTheDocument();
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "元に戻す" }));
    // 検証
    await waitFor(() => { expect(added).toHaveLength(1); });
    expect(added[0]).toMatchObject({ id: "C-1", body: "直す" });
  });
});

describe("DetailComments の修正の音声入力", () => {
  // レビュー中のコメントの修正の入力で録音し、「修正」で終えて書き込みを修正する（正常系）
  test("detail_comments_when_edit_voice", async () => {
    // 準備
    installFakeMedia();
    stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定" }] });
    const edited: unknown[] = [];
    const added = vi.fn();
    server.use(
      http.post("/api/comments", () => {
        added();
        return HttpResponse.json({ id: "C-9", created: "t", count: 2 }, { status: 201 });
      }),
      http.patch("/api/comments/:id", async ({ params, request }) => {
        const body = (await request.json()) as { body: string };
        edited.push({ id: params["id"], ...body });
        return HttpResponse.json({ id: params["id"], body: body.body, loc: null });
      }),
      http.get("/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", thread: null, target: "D-1", target_title: "D-1の題", loc: null, body: "確認: ", created: "2026-11-01T00:01:00+00:00" }], drafts: [] })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
    );
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    await userEvent.click(within(await within(panel).findByRole("group", { name: "詳細の表示" })).getByRole("button", { name: /^コメント/ }));
    await userEvent.click(await within(panel).findByRole("button", { name: "D-1 へのコメントを修正" }));
    const edit = (await within(panel).findByRole("textbox", { name: "D-1 へのコメントの本文" })).closest("form");
    if (edit === null) throw new Error("修正の入力が無い");
    // 実行
    await userEvent.click(within(edit).getByRole("button", { name: "音声で入力" }));
    await userEvent.click(await within(edit).findByRole("button", { name: "修正" }));
    // 検証: 挿入した全文で書き込みを修正して修正の入力を閉じ、その行の修正のボタンへフォーカスを移す
    await waitFor(() => { expect(edited).toHaveLength(1); });
    const [first] = edited as { id: string; body: string }[];
    expect(first?.id).toBe("C-1");
    expect(first?.body).toContain("案 A にする");
    await waitFor(() => { expect(within(panel).queryByRole("textbox", { name: "D-1 へのコメントの本文" })).toBeNull(); });
    await waitFor(() => expect(within(panel).getByRole("button", { name: "D-1 へのコメントを修正" })).toHaveFocus());
    expect(added).not.toHaveBeenCalled();
    removeFakeMedia();
  });

  // 詳細の全画面で始めた録音は、全画面を開く画面にする（正常系）
  test("detail_comments_when_full", async () => {
    // 準備
    installFakeMedia();
    stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定" }] });
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", thread: null, target: "D-1", target_title: "D-1の題", loc: null, body: "確認: ", created: "2026-11-01T00:01:00+00:00" }], drafts: [] })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
    );
    renderRoute("/?tab=decisions&id=D-1&full=1");
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(await within(dialog).findByRole("group", { name: "詳細の表示" })).getByRole("button", { name: /^コメント/ }));
    await userEvent.click(await within(dialog).findByRole("button", { name: "D-1 へのコメントを修正" }));
    const edit = (await within(dialog).findByRole("textbox", { name: "D-1 へのコメントの本文" })).closest("form");
    if (edit === null) throw new Error("修正の入力が無い");
    // 実行
    await userEvent.click(within(edit).getByRole("button", { name: "音声で入力" }));
    // 検証
    await waitFor(() => { expect(readVoiceState().session?.view).toBe("full"); });
    removeFakeMedia();
  });

  // CLAUDE.md への入力の読み上げの名前はファイル名へのコメントにする（正常系）
  test.each([
    { target: "local-rule", file: "CLAUDE.local.md", rule: "local" },
    { target: "workspace-rule", file: "CLAUDE.md", rule: "workspace" },
  ])("detail_comments_when_rule ($target)", async ({ file, rule }) => {
    // 準備
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    // 実行
    renderRoute(`/?rule=${rule}`);
    // 検証
    const pane = await screen.findByRole("complementary", { name: "CLAUDE.md のペイン" });
    expect(await within(pane).findByRole("textbox", { name: `${file} へのコメント` })).toBeInTheDocument();
  });

  // CLAUDE.md へのレビュー中の書き込みのボタンの名前はファイル名へのコメントで始まる（正常系）
  test.each([
    { target: "local-rule", file: "CLAUDE.local.md", rule: "local" },
    { target: "workspace-rule", file: "CLAUDE.md", rule: "workspace" },
  ])("detail_comments_when_rule (review, $target)", async ({ target, file, rule }) => {
    // 準備
    const items = [{ id: "C-1", target, target_title: file, loc: null, thread: null, body: "表の列を見直したい", created: "2026-11-01T00:00:00+00:00" }];
    server.use(http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })));
    renderRoute(`/?rule=${rule}`);
    const pane = await screen.findByRole("complementary", { name: "CLAUDE.md のペイン" });
    // 実行
    await userEvent.click(within(await within(pane).findByRole("group", { name: "詳細の表示" })).getByRole("button", { name: /^コメント/ }));
    // 検証
    expect(await within(pane).findByRole("button", { name: `${file} へのコメントを修正` })).toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: `${file} へのコメントを削除` })).toBeInTheDocument();
  });
});
