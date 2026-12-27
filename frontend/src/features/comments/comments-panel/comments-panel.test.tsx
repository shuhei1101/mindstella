import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { CommentsPanel } from "@/features/comments/comments-panel/comments-panel";
import { useEscapeClose } from "@/shared/hooks/use-escape-close";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { usePanelWidthStore } from "@/shared/stores/panel-width-store";
import { resetVoiceStore } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter, renderRoute } from "@/testing/render";

// 「レビューに追加」の後のフォーカスの移動先（テストごとに書き換える）
const focusTarget = vi.hoisted((): { current: "input" | "submit" } => ({ current: "input" }));
vi.mock("@/shared/stores/prefs-store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/stores/prefs-store")>()),
  useFocusAfterAddTarget: () => focusTarget.current,
}));

// スレッドの画面が読み込む文字起こしの状態（使用しない）
const transcription = http.get("/api/transcription", () => HttpResponse.json({ available: false, reason: null, detail: null, presets: [], preset: null }));

const thread = ({ id, status, summary }: { id: string; status: "open" | "closed"; summary: string }) => ({
  id,
  status,
  summary,
  tags: [],
  target: null,
  target_title: null,
  loc: null,
  events: [],
  keep: null,
  posts: [{ id: `${id}-1`, author: "ai", body: "質問", created: "2026-11-01T00:00:00+00:00", seen: true }],
});

afterEach(() => {
  focusTarget.current = "input";
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
  vi.unstubAllGlobals();
});

describe("CommentsPanel", () => {
  // スレッドを並べる（正常系）
  test("comments_panel", async () => {
    // 準備
    server.use(http.get("/api/threads", () => HttpResponse.json({ threads: [thread({ id: "TH-1", status: "open", summary: "一つ目" }), thread({ id: "TH-2", status: "open", summary: "二つ目" }), thread({ id: "TH-3", status: "closed", summary: "三つ目" })] })));
    // 実行
    renderRoute("/?panel=comments");
    // 検証
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    await waitFor(() => { expect(within(panel).getAllByRole("listitem")).toHaveLength(2); });
    expect(panel).toHaveTextContent("一つ目");
    expect(panel).not.toHaveTextContent("三つ目");
  });

  // 新規スレッドを溜める（正常系）
  test("comments_panel_when_new_thread", async () => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.post("/api/comments", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "C-3", created: "2026-11-01T00:00:00+00:00", count: 3 }, { status: 201 });
      }),
    );
    renderRoute("/?panel=comments");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "新規スレッド" }));
    await userEvent.type(within(panel).getByRole("textbox"), "全体の進め方");
    await userEvent.click(within(panel).getByRole("button", { name: /レビューに追加/ }));
    // 検証
    await waitFor(() => { expect(bodies).toHaveLength(1); });
    expect(bodies[0]).not.toHaveProperty("target");
  });

  // スレッドから一覧へ戻った後、開いていた行へフォーカスを戻す（正常系）
  test("comments_panel_when_back_focus", async () => {
    // 準備（描き直しより先に次のコマが来る順にする）
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      queueMicrotask(() => {
        callback(0);
      });
      return 0;
    });
    server.use(transcription, http.get("/api/threads", () => HttpResponse.json({ threads: [thread({ id: "TH-1", status: "open", summary: "一つ目" }), thread({ id: "TH-2", status: "open", summary: "二つ目" })] })));
    renderRoute("/?panel=comments&thread=TH-2");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    // 実行
    await userEvent.click(await within(panel).findByRole("button", { name: "一覧へ戻る" }));
    // 検証
    await waitFor(() => {
      expect(panel.querySelector('[data-focus="thread:TH-2"]')).toHaveFocus();
    });
  });

  // 戻す先の行が一覧に無いとき、フォーカスを移さない（正常系）
  test("comments_panel_when_back_without_row", async () => {
    // 準備（絞り込みはオープンのまま、クローズのスレッドを開く）
    server.use(transcription, http.get("/api/threads", () => HttpResponse.json({ threads: [thread({ id: "TH-1", status: "open", summary: "一つ目" }), thread({ id: "TH-2", status: "closed", summary: "二つ目" })] })));
    renderRoute("/?panel=comments&thread=TH-2");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    await userEvent.click(await within(panel).findByRole("button", { name: "一覧へ戻る" }));
    await within(panel).findByRole("group", { name: "スレッドの状態で絞る" });
    // 実行
    const closedFilter = within(within(panel).getByRole("group", { name: "スレッドの状態で絞る" })).getByRole("button", { name: /^クローズ/ });
    await userEvent.click(closedFilter);
    // 検証
    await waitFor(() => { expect(panel.querySelector('[data-focus="thread:TH-2"]')).not.toBeNull(); });
    expect(closedFilter).toHaveFocus();
  });

  // クローズにして戻った後、行が消えれば次の行へフォーカスを移す（一覧の並びは新しい順で TH-3・TH-2・TH-1）（正常系）
  test.each([
    { name: "all", search: "&tstatus=all", ids: ["TH-1", "TH-2", "TH-3"], close: "TH-2", focus: "thread:TH-2" },
    { name: "open-middle", search: "", ids: ["TH-1", "TH-2", "TH-3"], close: "TH-2", focus: "thread:TH-1" },
    { name: "open-last", search: "", ids: ["TH-1", "TH-2", "TH-3"], close: "TH-1", focus: "thread:TH-2" },
    { name: "open-only", search: "", ids: ["TH-1"], close: "TH-1", focus: null },
  ])("comments_panel_when_closed_focus ($name)", async ({ search, ids, close, focus }) => {
    // 準備
    const statuses = new Map<string, "open" | "closed">(ids.map((id) => [id, "open"]));
    server.use(
      transcription,
      http.get("/api/threads", () => HttpResponse.json({ threads: ids.map((id) => thread({ id, status: statuses.get(id) ?? "open", summary: `${id} の話` })) })),
      http.post("/api/threads/:id/seen", ({ params }) => HttpResponse.json({ id: params["id"], seen: [] })),
      http.patch("/api/threads/:id", ({ params }) => {
        statuses.set(String(params["id"]), "closed");
        return HttpResponse.json({ id: params["id"], status: "closed", changed: true });
      }),
    );
    renderRoute(`/?panel=comments&thread=${close}${search}`);
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    const before = window.history.length;
    // 実行
    await userEvent.click(await within(panel).findByRole("button", { name: "クローズにする" }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).has("thread")).toBe(false); });
    expect(window.history.length).toBe(before);
    await waitFor(() => {
      const target = focus === null ? within(panel).getByText("オープンのスレッドはありません。") : panel.querySelector(`[data-focus="${focus}"]`);
      expect(target).toHaveFocus();
    });
  });

  // スレッドが読み込めない（異常系）
  test("comments_panel_when_threads_failed", async () => {
    // 準備
    server.use(http.get("/api/threads", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "読めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })));
    // 実行
    renderRoute("/?panel=comments");
    // 検証
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    expect(await within(panel).findByRole("alert")).toHaveTextContent("スレッドを読めませんでした。");
  });
  // 新規スレッドを溜めた後のフォーカスを移動先に従わせる（正常系）
  test.each([
    { target: "input" as const },
    { target: "submit" as const },
  ])("comments_panel_when_focus_after_add ($target)", async ({ target }) => {
    // 準備
    focusTarget.current = target;
    server.use(http.post("/api/comments", () => HttpResponse.json({ id: "C-3", created: "2026-11-01T00:00:00+00:00", count: 3 }, { status: 201 })));
    renderRoute("/?panel=comments");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    // 実行（入力欄へ戻すかを確認するときはボタンを押し、戻さないかを確認するときは入力欄で Ctrl+Enter を押す）
    await userEvent.click(within(panel).getByRole("button", { name: "新規スレッド" }));
    await userEvent.type(within(panel).getByRole("textbox"), "全体の進め方");
    if (target === "submit") await userEvent.keyboard("{Control>}{Enter}{/Control}");
    else await userEvent.click(within(panel).getByRole("button", { name: /レビューに追加/ }));
    // 検証
    const focused = target === "submit" ? () => within(panel).getByRole("button", { name: "レビューに追加" }) : () => within(panel).getByRole("textbox");
    await waitFor(() => expect(focused()).toHaveFocus());
  });

  // 音声で新規スレッドの書き込みをレビュー中に溜める（正常系）
  test.each([
    { target: "input" as const, focuses: 1 },
    { target: "submit" as const, focuses: 0 },
  ])("comments_panel_when_voice ($target)", async ({ target, focuses }) => {
    // 準備
    focusTarget.current = target;
    installFakeMedia();
    installFakeWakeLock();
    const added: unknown[] = [];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
      http.put("/api/drafts", () => HttpResponse.json({ ok: true })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "x" })),
      http.post("/api/comments", async ({ request }) => {
        added.push(await request.json());
        return HttpResponse.json({ id: "C-3", created: "2026-11-09T00:00:00+00:00", count: 3 }, { status: 201 });
      }),
    );
    renderRoute("/?panel=comments");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    await userEvent.click(within(panel).getByRole("button", { name: "新規スレッド" }));
    await userEvent.click(await within(panel).findByRole("button", { name: "音声で入力" }));
    await within(panel).findByRole("button", { name: "挿入" });
    const focused = vi.fn();
    within(panel).getByRole("textbox", { hidden: true }).addEventListener("focus", focused);
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "レビューに追加" }));
    // 検証
    expect(await within(panel).findByText("レビューに追加しました（レビュー中 3 件）。")).toBeInTheDocument();
    expect(added).toHaveLength(1);
    expect(added[0]).toMatchObject({ body: "x" });
    const field = within(panel).getByRole("textbox");
    expect(field).toHaveValue("");
    await waitFor(() => expect(target === "submit" ? within(panel).getByRole("button", { name: "レビューに追加" }) : field).toHaveFocus());
    expect(focused).toHaveBeenCalledTimes(focuses);
  });

  // スレッドの一覧・スレッド・レビュー中の書き込みで同じ幅を使用する（正常系）
  test.each(["/?panel=comments", "/?panel=comments&thread=TH-1", "/?panel=comments&review=1"])(
    "comments_panel_when_width_shared: %s",
    async (path) => {
      // 準備
      window.innerWidth = 1440;
      usePanelWidthStore.setState({ leftWidth: 520 });
      server.use(
        transcription,
        http.get("/api/threads", () => HttpResponse.json({ threads: [thread({ id: "TH-1", status: "open", summary: "一つ目" })] })),
        http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
      );
      // 実行
      renderRoute(path);
      // 検証
      const panel = await screen.findByRole("dialog", { name: "コメント" });
      expect(panel.style.width).toBe("520px");
      expect(within(panel).getAllByRole("separator", { name: "コメントの一覧の幅" })).toHaveLength(1);
      usePanelWidthStore.setState({ leftWidth: null });
    },
  );
  // 詳細パネルを上に出した間はモーダルにせず、グレーアウトを押すと閉じる（正常系）
  test("comments_panel_when_detail_raised", async () => {
    // 準備
    window.innerWidth = 1440;
    const { container, router } = await renderInPreviewRouter({ path: "/?panel=comments", ui: <CommentsPanel onOpenItem={vi.fn()} onOpenChangeSet={vi.fn()} detailRaised /> });
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    // 実行
    const scrim = container.querySelector<HTMLElement>("[data-scrim]");
    if (scrim === null) throw new Error("グレーアウトが描かれていない");
    await userEvent.click(scrim);
    // 検証
    expect(panel).not.toHaveAttribute("aria-modal", "true");
    await waitFor(() => { expect(router.state.location.search).not.toHaveProperty("panel"); });
  });

  // 右のパネルの後ろになった間は操作できない（正常系）
  test.each([true, false])("comments_panel_when_inert (%s)", async (inert) => {
    // 実行
    await renderInPreviewRouter({ path: "/?panel=comments", ui: <CommentsPanel onOpenItem={vi.fn()} onOpenChangeSet={vi.fn()} inert={inert} /> });
    // 検証
    expect((await screen.findByRole("dialog", { name: "コメント" })).hasAttribute("inert")).toBe(inert);
  });
});

describe("CommentsPanel close and Esc", () => {
  const useThreads = (): void => {
    server.use(
      transcription,
      http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
      http.get("/api/threads", () => HttpResponse.json({ threads: [{ ...thread({ id: "TH-1", status: "open", summary: "一つ目" }), tags: ["画面"] }] })),
      http.post("/api/threads/:id/seen", ({ params }) => HttpResponse.json({ id: params["id"], seen: [] })),
    );
  };

  // 閉じるボタンのツールチップは、Esc で閉じる一覧でのみ Esc を案内する（正常系）
  test.each([
    { name: "list", search: "", title: "閉じる（Esc）", keys: "Escape" },
    { name: "thread", search: "&thread=TH-1", title: "閉じる", keys: null },
    { name: "review", search: "&review=1", title: "閉じる", keys: null },
  ])("comments_panel_when_close_title ($name)", async ({ search, title, keys }) => {
    // 準備
    useThreads();
    // 実行
    renderRoute(`/?panel=comments${search}`);
    // 検証
    const close = await screen.findByRole("button", { name: "コメントの一覧を閉じる" });
    expect(close).toHaveAttribute("data-tooltip", title);
    expect(close.getAttribute("aria-keyshortcuts")).toBe(keys);
  });

  // 新規スレッドの入力とタグの絞り込みの × のツールチップ（正常系）
  test("comments_panel_when_close_title (inner)", async () => {
    // 準備
    useThreads();
    renderRoute("/?panel=comments&ttag=%E7%94%BB%E9%9D%A2");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "新規スレッド" }));
    // 検証
    expect(within(panel).getByRole("button", { name: "新規スレッドの入力を閉じる" })).toHaveAttribute("data-tooltip", "閉じる");
    expect(await within(panel).findByRole("button", { name: "タグ「画面」の絞り込みを外す" })).toHaveAttribute("data-tooltip", "タグ「画面」の絞り込みを外す");
  });

  // Esc で前の画面へ戻る（正常系）
  test.each([
    { name: "list", search: "", removed: "panel", kept: null, focus: null },
    { name: "thread", search: "&thread=TH-1", removed: "thread", kept: "comments", focus: "thread:TH-1" },
    { name: "review", search: "&review=1", removed: "review", kept: "comments", focus: null },
  ])("comments_panel_when_escape ($name)", async ({ search, removed, kept, focus }) => {
    // 準備
    useThreads();
    renderRoute(`/?panel=comments${search}`);
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    if (removed !== "panel") await within(panel).findByRole("button", { name: /戻る/ });
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).has(removed)).toBe(false); });
    expect(new URLSearchParams(window.location.search).get("panel")).toBe(kept);
    if (focus !== null) await waitFor(() => { expect(panel.querySelector(`[data-focus="${focus}"]`)).toHaveFocus(); });
  });
});

/** コメントの一覧を、トップバーのボタンの代わりのボタンの横に描く */
const PanelHost = () => {
  const { search } = usePreviewSearch();
  useEscapeClose({ raised: false, overlapsLeft: false, ruleShown: false });
  return (
    <>
      <button type="button" data-focus="open:comments">コメントを開く</button>
      <main />
      {search.panel === "comments" ? <CommentsPanel onOpenItem={vi.fn()} onOpenChangeSet={vi.fn()} /> : null}
    </>
  );
};

describe("CommentsPanel focus", () => {
  // 閉じた後に、コメントのボタンへフォーカスを移す（正常系）
  test.each([
    { name: "button", close: async () => { await userEvent.click(screen.getByRole("button", { name: "コメントの一覧を閉じる" })); } },
    { name: "escape", close: async () => { await userEvent.keyboard("{Escape}"); } },
    { name: "scrim", close: async () => { await userEvent.click(document.querySelector("[data-scrim]") ?? document.body); } },
  ])("comments_panel_when_closed ($name)", async ({ close }) => {
    // 準備
    server.use(transcription);
    await renderInPreviewRouter({ path: "/?panel=comments", ui: <PanelHost /> });
    await waitFor(() => { expect(screen.getByRole("heading", { name: "コメント" })).toHaveFocus(); });
    // 実行
    await close();
    // 検証
    await waitFor(() => { expect(screen.getByRole("button", { name: "コメントを開く" })).toHaveFocus(); });
    expect(screen.queryByRole("dialog", { name: "コメント" })).toBeNull();
  });

  /** オープンのスレッド TH-1〜TH-51 */
  const threadsOf = (count: number) => Array.from({ length: count }, (_, at) => thread({ id: `TH-${String(at + 1)}`, status: "open", summary: `${String(at + 1)} 件目の話` }));
  /** 一覧に並んだスレッドの行の数 */
  const rowsIn = (panel: HTMLElement): number => panel.querySelectorAll('[data-focus^="thread:"]').length;

  // 50 件ずつに分け、未送信の新規スレッドはどのページでも先頭に並べる（正常系）
  test("comments_panel_when_paged", async () => {
    // 準備
    const scrollTo = vi.fn();
    Element.prototype.scrollTo = scrollTo;
    server.use(
      http.get("/api/threads", () => HttpResponse.json({ threads: threadsOf(51) })),
      http.get("/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", target: null, target_title: null, loc: null, thread: null, body: "未送信の話", created: "2026-11-02T00:00:00+00:00" }], drafts: [] })),
    );
    renderRoute("/?panel=comments");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    const pager = await within(panel).findByRole("navigation", { name: "スレッドの一覧のページ" });
    await within(panel).findByText("未送信の話");
    const before = window.history.length;
    expect(rowsIn(panel)).toBe(51);
    expect(within(pager).getByRole("status")).toHaveTextContent("51 件中 1〜50 件");
    // 実行
    await userEvent.click(within(pager).getByRole("button", { name: "次のページ" }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("tpage")).toBe("2"); });
    await waitFor(() => { expect(rowsIn(panel)).toBe(2); });
    expect(within(panel).getByText("未送信の話")).toBeInTheDocument();
    expect(window.history.length).toBe(before);
    await waitFor(() => { expect(scrollTo).toHaveBeenCalledWith({ top: 0 }); });
  });

  // 読み込んだ後に、範囲を超えた tpage を置き換える（正常系）
  test("comments_panel_when_page_out_of_range", async () => {
    // 準備
    server.use(http.get("/api/threads", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "threads.yaml を読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })));
    const { queryClient } = renderRoute("/?panel=comments&tpage=9");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    const before = window.history.length;
    const tpage = (): string | null => new URLSearchParams(window.location.search).get("tpage");
    // 検証（読み込めていない間）
    await within(panel).findByText(/スレッドを読めませんでした/);
    expect(tpage()).toBe("9");
    // 実行・検証（読み込めた後）
    server.use(http.get("/api/threads", () => HttpResponse.json({ threads: threadsOf(51) })));
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => { expect(tpage()).toBe("2"); });
    await waitFor(() => { expect(rowsIn(panel)).toBe(1); });
    // 実行・検証（再読み込みの応答が 50 件になった後）
    server.use(http.get("/api/threads", () => HttpResponse.json({ threads: threadsOf(50) })));
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => { expect(tpage()).toBeNull(); });
    expect(window.history.length).toBe(before);
  });

  // 最後のページの行をクローズにすると、前のページの末尾へ移る（正常系）
  test("comments_panel_when_last_page_closed", async () => {
    // 準備
    const threads = threadsOf(51);
    const closed = new Set<string>();
    server.use(
      transcription,
      http.get("/api/threads", () => HttpResponse.json({ threads: threads.map((entry) => ({ ...entry, status: closed.has(entry.id) ? "closed" : "open" })) })),
      http.post("/api/threads/:id/seen", ({ params }) => HttpResponse.json({ id: params["id"], seen: [] })),
      http.patch("/api/threads/:id", ({ params }) => {
        closed.add(String(params["id"]));
        return HttpResponse.json({ id: params["id"], status: "closed", changed: true });
      }),
    );
    renderRoute("/?panel=comments&tpage=2");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    await waitFor(() => { expect(rowsIn(panel)).toBe(1); });
    await userEvent.click(panel.querySelector<HTMLElement>('[data-focus^="thread:"]') ?? panel);
    // 実行
    await userEvent.click(await within(panel).findByRole("button", { name: "クローズにする" }));
    // 検証
    await waitFor(() => { expect(rowsIn(panel)).toBe(50); });
    expect(new URLSearchParams(window.location.search).has("tpage")).toBe(false);
    await waitFor(() => { expect([...panel.querySelectorAll('[data-focus^="thread:"]')].at(-1)).toHaveFocus(); });
  });
});
