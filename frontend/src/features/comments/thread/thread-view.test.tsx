import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { requestPost, revealPost, takeRequestedPost } from "@/shared/core/thread-ids";
import { resetVoiceStore } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { CLAUDE_MD_FILES } from "@/testing/msw/claude-md";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";
import viewClasses from "@/features/comments/thread/thread-view.module.css";
import postClasses from "@/features/comments/shared/thread-post.module.css";

/** 上のフォルダの CLAUDE.md の向け先 */
const VIDEO_TARGET = CLAUDE_MD_FILES.find((file) => file.id === "video")?.target ?? "";

// 「レビューに追加」の後のフォーカスの移動先（テストごとに書き換える）
const focusTarget = vi.hoisted((): { current: "input" | "submit" } => ({ current: "input" }));
vi.mock("@/shared/stores/prefs-store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/stores/prefs-store")>()),
  useFocusAfterAddTarget: () => focusTarget.current,
}));

// ThreadPost に渡った `fold` を書き込みの ID ごとに残す（本物の描画はそのまま）
const folds = vi.hoisted(() => new Map<string, boolean | undefined>());
vi.mock("@/features/comments/shared/thread-post", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/features/comments/shared/thread-post")>();
  const ThreadPost = (props: Parameters<typeof original.ThreadPost>[0]) => {
    if (props.post !== undefined && props.post !== null) folds.set(props.post.id, (props as { fold?: boolean }).fold);
    return original.ThreadPost(props);
  };
  return { ...original, ThreadPost };
});

// 並びの中のツールチップを開いているか（テストが書き換える）
const tip = vi.hoisted(() => ({ open: false }));
vi.mock("@/shared/core/term-tips", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/shared/core/term-tips")>()), hasOpenTip: () => tip.open }));

/** 要素の大きさの変化を、テストから通知できるようにする */
const stubResizeObserver = (): { notify: (target: Element) => void } => {
  const observers = new Set<{ callback: () => void; targets: Set<Element> }>();
  vi.stubGlobal("ResizeObserver", class {
    private readonly entry: { callback: () => void; targets: Set<Element> };
    constructor(callback: () => void) {
      this.entry = { callback, targets: new Set() };
      observers.add(this.entry);
    }
    observe(target: Element): void { this.entry.targets.add(target); }
    unobserve(target: Element): void { this.entry.targets.delete(target); }
    disconnect(): void { this.entry.targets.clear(); }
  });
  return {
    notify: (target) => {
      for (const { callback, targets } of observers) if (targets.has(target)) callback();
    },
  };
};

/** スレッドを開く前に押したキーのイベントを送信する */
const dispatchOldKey = (): void => {
  const event = new KeyboardEvent("keydown", { key: "Enter", bubbles: true });
  Object.defineProperty(event, "timeStamp", { value: 0 });
  document.body.dispatchEvent(event);
};

const unseen = {
  threads: [
    {
      id: "TH-1",
      status: "open",
      summary: "案の選び方",
      tags: [],
      target: null,
      target_title: null,
      loc: null,
      events: [],
      keep: null,
      posts: [{ id: "TH-1-1", author: "ai", body: "どちらにしますか", created: "2026-11-01T00:00:00+00:00", seen: false }],
    },
  ],
};

// 利用者の保持の記録
const KEEP = { author: "user", reason: null, created: "2026-11-02T00:00:00+00:00" } as const;

afterEach(() => {
  vi.restoreAllMocks();
  folds.clear();
  focusTarget.current = "input";
  tip.open = false;
  resetVoiceStore();
  removeFakeWakeLock();
  vi.unstubAllGlobals();
});

describe("ThreadView", () => {
  // 既読にする（正常系）
  test("thread_view", async () => {
    // 準備
    let calls = 0;
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => {
        calls += 1;
        return HttpResponse.json({ id: "TH-1", seen: ["TH-1-1"] });
      }),
    );
    // 実行
    renderRoute("/?panel=comments&thread=TH-1");
    // 検証
    await screen.findByText("どちらにしますか");
    await waitFor(() => { expect(calls).toBe(1); });
  });

  // 書き込みの並びをパネルの幅より広げない（正常系）
  test("thread_view_when_wide_table", async () => {
    // 準備
    server.use(http.get("/api/threads", () => HttpResponse.json(unseen)), http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: ["TH-1-1"] })));
    // 実行
    renderRoute("/?panel=comments&thread=TH-1");
    // 検証
    const post = await screen.findByText("どちらにしますか");
    const list = post.closest("ol");
    expect(list).toHaveClass(viewClasses.list);
    expect(post.closest("article")).toHaveClass(postClasses.post);
  });

  // 見出しの向けた項目の行をパネルの幅に収め、ID を折り返さずタイトルを省略する（正常系）
  test("thread_view_when_long_target", async () => {
    // 準備
    const targeted = { threads: [{ ...unseen.threads[0], target: "D-1", target_title: "D-1の題" }] };
    server.use(http.get("/api/threads", () => HttpResponse.json(targeted)), http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: ["TH-1-1"] })));
    // 実行
    renderRoute("/?panel=comments&thread=TH-1");
    // 検証
    await screen.findByText("どちらにしますか");
    const button = await screen.findByRole("button", { name: /^D-1\s*D-1の題$/ });
    const [id, title] = [...button.querySelectorAll("span")];
    expect(button).toHaveClass(viewClasses.target);
    expect(id).toHaveClass(viewClasses.targetId);
    expect(title).toHaveClass(viewClasses.targetTitle);
  });

  // 失敗した後に呼び直さない（異常系）
  test("thread_view_when_seen_failed", async () => {
    // 準備
    let calls = 0;
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => {
        calls += 1;
        return HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "書けません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    await screen.findByText("どちらにしますか");
    await waitFor(() => { expect(calls).toBe(1); });
    // 実行
    await new Promise((resolve) => window.setTimeout(resolve, 300));
    const before = calls;
    await userEvent.click(screen.getByRole("button", { name: /一覧へ戻る/ }));
    await userEvent.click(await within(screen.getByRole("dialog", { name: "コメント" })).findByRole("button", { name: /案の選び方/ }));
    // 検証
    expect(before).toBe(1);
    await waitFor(() => { expect(calls).toBe(2); });
  });

  // 理由を聞かずにクローズにし、一覧へ戻る（正常系）
  test("thread_view_when_close", async () => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.patch("/api/threads/:id", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ id: "TH-1", status: "closed", changed: true });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "クローズにする" }));
    // 検証
    expect(screen.queryByRole("textbox", { name: "理由（任意）" })).toBeNull();
    await waitFor(() => { expect(bodies).toEqual([{ status: "closed", reason: null }]); });
    await waitFor(() => { expect(new URLSearchParams(window.location.search).has("thread")).toBe(false); });
  });

  // オープンに戻した後、この画面に留まり「クローズにする」へフォーカスを戻す（正常系）
  test("thread_view_when_reopen_focus", async () => {
    // 準備（描き直しより先に次のコマが来る順にする）
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      queueMicrotask(() => {
        callback(0);
      });
      return 0;
    });
    let status = "closed";
    const bodies: unknown[] = [];
    server.use(
      http.get("/api/threads", () => HttpResponse.json({ threads: [{ ...unseen.threads[0], status }] })),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.patch("/api/threads/:id", async ({ request }) => {
        bodies.push(await request.json());
        status = "open";
        return HttpResponse.json({ id: "TH-1", status: "open", changed: true });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "オープンに戻す" }));
    // 検証
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "クローズにする" })).toHaveFocus();
    });
    expect(bodies).toEqual([{ status: "open", reason: null }]);
    expect(new URLSearchParams(window.location.search).get("thread")).toBe("TH-1");
  });

  // 状態を変えられなかったら理由を出し、画面に留まる（異常系）
  test("thread_view_when_status_failed", async () => {
    // 準備
    let calls = 0;
    let alertBeforeSecond: boolean | null = null;
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.patch("/api/threads/:id", () => {
        calls += 1;
        if (calls === 2) alertBeforeSecond = screen.queryByRole("alert") !== null;
        return HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "未読の書き込みがあります" }, { status: 409, headers: { "Content-Type": "application/problem+json" } });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "クローズにする" }));
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent("クローズにできませんでした。未読の書き込みがあります");
    expect(new URLSearchParams(window.location.search).get("thread")).toBe("TH-1");
    await userEvent.click(screen.getByRole("button", { name: "クローズにする" }));
    await waitFor(() => { expect(calls).toBe(2); });
    expect(alertBeforeSecond).toBe(false);
  });

  // 保持の付与と解除を送信し、押した状態と記録に反映する（正常系）
  test("thread_view_when_keep", async () => {
    // 準備
    let keep: typeof KEEP | null = null;
    const bodies: { status: string; reason: string | null }[] = [];
    server.use(
      http.get("/api/threads", () => HttpResponse.json({ threads: [{ ...unseen.threads[0], keep }] })),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.patch("/api/threads/:id", async ({ request }) => {
        const body = (await request.json()) as { status: string; reason: string | null };
        bodies.push(body);
        keep = body.status === "keep" ? KEEP : null;
        return HttpResponse.json({ id: "TH-1", status: "open", kept: keep !== null, changed: true });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    const name = { name: "保持" };
    // 実行・検証（付与）
    await userEvent.click(await screen.findByRole("button", name));
    const record = await screen.findByText("あなたが保持しました");
    expect(record.closest("li")).toBe(record.closest("ol")?.lastElementChild);
    expect(screen.getByRole("button", name)).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => { expect(screen.getByRole("button", name)).toHaveFocus(); });
    // 実行・検証（解除）
    await userEvent.click(screen.getByRole("button", name));
    await waitFor(() => { expect(screen.queryByText("あなたが保持しました")).toBeNull(); });
    expect(screen.getByRole("button", name)).toHaveAttribute("aria-pressed", "false");
    await waitFor(() => { expect(screen.getByRole("button", name)).toHaveFocus(); });
    expect(bodies).toEqual([{ status: "keep", reason: null }, { status: "open", reason: null }]);
    expect(new URLSearchParams(window.location.search).get("thread")).toBe("TH-1");
  });

  // クローズのスレッドには保持を出さない（正常系）
  test.each([
    { status: "open", expected: 1 },
    { status: "closed", expected: 0 },
  ])("thread_view_when_keep_hidden (status: $status)", async ({ status, expected }) => {
    // 準備
    server.use(
      http.get("/api/threads", () => HttpResponse.json({ threads: [{ ...unseen.threads[0], status }] })),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
    );
    // 実行
    renderRoute("/?panel=comments&thread=TH-1");
    // 検証
    await screen.findByRole("button", { name: /クローズにする|オープンに戻す/ });
    expect(screen.queryAllByRole("button", { name: "保持" })).toHaveLength(expected);
  });

  // 保持を変えられなかったら理由を出す（異常系）
  test.each([
    { name: "keep", kept: false, expected: "保持できませんでした。クローズのスレッドです" },
    { name: "release", kept: true, expected: "保持を解除できませんでした。クローズのスレッドです" },
  ])("thread_view_when_keep_failed ($name)", async ({ kept, expected }) => {
    // 準備
    server.use(
      http.get("/api/threads", () => HttpResponse.json({ threads: [{ ...unseen.threads[0], keep: kept ? KEEP : null }] })),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.patch("/api/threads/:id", () => HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "クローズのスレッドです" }, { status: 409, headers: { "Content-Type": "application/problem+json" } })),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "保持" }));
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent(expected);
    expect(screen.getByRole("button", { name: "保持" })).toHaveAttribute("aria-pressed", String(kept));
  });

  // 片方の応答を待つ間は、もう片方を押せない（正常系）
  test.each([
    { pressed: "保持", other: "クローズにする" },
    { pressed: "クローズにする", other: "保持" },
  ])("thread_view_when_status_pending ($pressed)", async ({ pressed, other }) => {
    // 準備
    let calls = 0;
    let release = (): void => undefined;
    const answered = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.patch("/api/threads/:id", async () => {
        calls += 1;
        await answered;
        return HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "断る" }, { status: 409, headers: { "Content-Type": "application/problem+json" } });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: pressed }));
    // 検証
    await waitFor(() => { expect(calls).toBe(1); });
    expect(screen.getByRole("button", { name: other })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: other }));
    release();
    await waitFor(() => { expect(screen.getByRole("button", { name: other })).toBeEnabled(); });
    expect(calls).toBe(1);
  });

  // 音声で返信をレビュー中に溜める（正常系）
  test.each([
    { target: "input" as const, focuses: 1 },
    { target: "submit" as const, focuses: 0 },
  ])("thread_view_when_voice ($target)", async ({ target, focuses }) => {
    // 準備
    focusTarget.current = target;
    installFakeMedia();
    installFakeWakeLock();
    const added: unknown[] = [];
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
      http.put("/api/drafts", () => HttpResponse.json({ ok: true })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "x" })),
      http.post("/api/comments", async ({ request }) => {
        added.push(await request.json());
        return HttpResponse.json({ id: "C-3", created: "2026-11-09T00:00:00+00:00", count: 3 }, { status: 201 });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    await screen.findByText("どちらにしますか");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    await userEvent.click(await within(panel).findByRole("button", { name: "音声で入力" }));
    await within(panel).findByRole("button", { name: "挿入" });
    const focused = vi.fn();
    within(panel).getByRole("textbox", { hidden: true }).addEventListener("focus", focused);
    // 実行
    await userEvent.click(within(panel).getByRole("button", { name: "レビューに追加" }));
    // 検証
    expect(await within(panel).findByText("レビューに追加しました（レビュー中 3 件）。")).toBeInTheDocument();
    expect(added).toHaveLength(1);
    expect(added[0]).toMatchObject({ thread: "TH-1", body: "x" });
    const field = within(panel).getByRole("textbox");
    expect(field).toHaveValue("");
    await waitFor(() => expect(target === "submit" ? within(panel).getByRole("button", { name: "レビューに追加" }) : field).toHaveFocus());
    expect(focused).toHaveBeenCalledTimes(focuses);
    removeFakeMedia();
  });

  // 「挿入」で終えた返信は溜めない（正常系）
  test("thread_view_when_voice_inserted", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const delivered = vi.fn();
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "x" })),
      http.post("/api/comments", () => {
        delivered("comments");
        return HttpResponse.json({ id: "C-1", created: "2026-11-14T00:00:00+00:00", count: 1 }, { status: 201 });
      }),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    await screen.findByText("どちらにしますか");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "音声で入力" }));
    await userEvent.click(await screen.findByRole("button", { name: "挿入" }));
    // 検証
    expect(await screen.findByText("文字起こしの結果を挿入しました。")).toBeInTheDocument();
    expect(within(screen.getByRole("dialog", { name: "コメント" })).getByRole("textbox")).toHaveValue("x");
    expect(delivered).not.toHaveBeenCalled();
    removeFakeMedia();
  });

  // 返信を溜めた後のフォーカスを移動先に従わせる（正常系）
  test.each([
    { target: "input" as const },
    { target: "submit" as const },
  ])("thread_view_when_focus_after_add ($target)", async ({ target }) => {
    // 準備
    focusTarget.current = target;
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.post("/api/comments", () => HttpResponse.json({ id: "C-1", created: "2026-11-01T00:00:00+00:00", count: 1 }, { status: 201 })),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    await screen.findByText("どちらにしますか");
    const panel = await screen.findByRole("dialog", { name: "コメント" });
    // 実行（入力欄へ戻すかを確認するときはボタンを押し、戻さないかを確認するときは入力欄で Ctrl+Enter を押す）
    await userEvent.type(within(panel).getByRole("textbox"), "案 A にする");
    if (target === "submit") await userEvent.keyboard("{Control>}{Enter}{/Control}");
    else await userEvent.click(within(panel).getByRole("button", { name: /レビューに追加/ }));
    // 検証
    const focused = target === "submit" ? () => within(panel).getByRole("button", { name: "レビューに追加" }) : () => within(panel).getByRole("textbox");
    await waitFor(() => expect(focused()).toHaveFocus());
  });

  // 書き込みの並びにスレッドごとの識別子を付ける（正常系）
  test("thread_view_when_scroll_id", async () => {
    // 準備
    server.use(http.get("/api/threads", () => HttpResponse.json(unseen)), http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: ["TH-1-1"] })));
    // 実行
    renderRoute("/?panel=comments&thread=TH-1");
    // 検証
    const post = await screen.findByText("どちらにしますか");
    expect(post.closest("ol")).toHaveAttribute("data-scroll-restoration-id", "thread:TH-1");
  });

  // 書き込みの並びへ Tab で移れ、リストの意味を保つ（正常系）
  test.each([
    { name: "sent", path: "/?panel=comments&thread=TH-1", items: [], text: "どちらにしますか" },
    { name: "pending_new", path: "/?panel=comments&thread=C-1", items: [{ id: "C-1", thread: null, target: null, target_title: null, loc: null, body: "まだ送信していない本文", created: "2026-11-01T00:01:00+00:00" }], text: "まだ送信していない本文" },
  ])("thread_view_when_list_focusable ($name)", async ({ path, items, text }) => {
    // 準備
    server.use(
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: ["TH-1-1"] })),
      http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })),
    );
    // 実行
    renderRoute(path);
    // 検証
    const list = await screen.findByRole("list", { name: "スレッドの書き込み" });
    expect(await within(list).findByText(text)).toBeInTheDocument();
    expect(list).toHaveAttribute("tabindex", "0");
    expect(list).not.toHaveAttribute("role");
  });
});

describe("ThreadView の修正の音声入力", () => {
  // レビュー中の返信の修正の入力で録音し、「修正」で終えて書き込みを修正する（正常系）
  test("thread_view_when_edit_voice", async () => {
    // 準備
    installFakeMedia();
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
      http.get("/api/threads", () => HttpResponse.json(unseen)),
      http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: [] })),
      http.get("/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", thread: "TH-1", target: null, target_title: null, loc: null, body: "確認: ", created: "2026-11-01T00:01:00+00:00" }], drafts: [] })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
    );
    renderRoute("/?panel=comments&thread=TH-1");
    await userEvent.click(await screen.findByRole("button", { name: "TH-1 への返信を修正" }));
    const edit = (await screen.findByRole("textbox", { name: "TH-1 への返信の本文" })).closest("form");
    if (edit === null) throw new Error("修正の入力が無い");
    // 実行
    await userEvent.click(within(edit).getByRole("button", { name: "音声で入力" }));
    await userEvent.click(await within(edit).findByRole("button", { name: "修正" }));
    // 検証: 挿入した全文で書き込みを修正して修正の入力を閉じ、その書き込みの修正のアイコンへフォーカスを移す
    await waitFor(() => { expect(edited).toHaveLength(1); });
    const [first] = edited as { id: string; body: string }[];
    expect(first?.id).toBe("C-1");
    expect(first?.body).toContain("案 A にする");
    await waitFor(() => { expect(screen.queryByRole("textbox", { name: "TH-1 への返信の本文" })).toBeNull(); });
    await waitFor(() => expect(screen.getByRole("button", { name: "TH-1 への返信を修正" })).toHaveFocus());
    expect(added).not.toHaveBeenCalled();
    // 実行: 「修正」を押して閉じたときも同じアイコンへ移す
    await userEvent.click(screen.getByRole("button", { name: "TH-1 への返信を修正" }));
    await userEvent.click(within((await screen.findByRole("textbox", { name: "TH-1 への返信の本文" })).closest("form") as HTMLElement).getByRole("button", { name: "修正" }));
    // 検証
    await waitFor(() => expect(screen.getByRole("button", { name: "TH-1 への返信を修正" })).toHaveFocus());
    removeFakeMedia();
  });

  // 開いたら最新の書き込みへ移る（正常系）
  test("thread_view_when_open_latest", async () => {
    // 準備
    const three = {
      threads: [
        {
          ...unseen.threads[0],
          posts: [
            { id: "TH-1-1", author: "ai", body: "1 件目", created: "2026-11-01T00:00:00+00:00", seen: true },
            { id: "TH-1-2", author: "user", body: "2 件目", created: "2026-11-02T00:00:00+00:00", seen: true },
            { id: "TH-1-3", author: "ai", body: "3 件目", created: "2026-11-03T00:00:00+00:00", seen: true },
          ],
        },
      ],
    };
    server.use(http.get("/api/threads", () => HttpResponse.json(three)));
    vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
      return this.closest("article")?.textContent.includes("3 件目") === true ? 400 : 0;
    });
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(1000);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
    // 実行
    renderRoute("/?panel=comments&thread=TH-1");
    // 検証
    const latest = (await screen.findByText("3 件目")).closest("article");
    await waitFor(() => expect(latest).toHaveFocus());
    const list = latest?.closest("ol");
    expect(list?.scrollTop).toBe(400);
    expect(["TH-1-1", "TH-1-2", "TH-1-3"].map((id) => folds.get(id) === true)).toEqual([true, true, false]);
  });

  // 書き込みの高さが変わったら、利用者が操作するまで最新の書き込みへ合わせ直す（正常系）
  test.each([
    { name: "idle", act: () => undefined, expected: 400 },
    { name: "wheel", act: () => { fireEvent.wheel(document.body); }, expected: 100 },
    { name: "reply_key", act: () => { fireEvent.keyDown(screen.getByRole("textbox"), { key: "a" }); }, expected: 100 },
    { name: "opening_key", act: () => { dispatchOldKey(); }, expected: 400 },
    { name: "tip_by_pointer", act: () => { fireEvent(document.body, new Event("pointermove", { bubbles: true })); tip.open = true; }, expected: 100 },
    { name: "tip_without_pointer", act: () => { tip.open = true; }, expected: 400 },
    { name: "tip_closed", act: () => { fireEvent(document.body, new Event("pointermove", { bubbles: true })); tip.open = true; tip.open = false; }, expected: 400 },
  ])("thread_view_when_height_changed（$name）", async ({ act: operate, expected }) => {
    // 準備
    const observers = stubResizeObserver();
    const three = {
      threads: [
        {
          ...unseen.threads[0],
          posts: [
            { id: "TH-1-1", author: "ai", body: "1 件目", created: "2026-11-01T00:00:00+00:00", seen: true },
            { id: "TH-1-2", author: "user", body: "2 件目", created: "2026-11-02T00:00:00+00:00", seen: true },
            { id: "TH-1-3", author: "ai", body: "3 件目", created: "2026-11-03T00:00:00+00:00", seen: true },
          ],
        },
      ],
    };
    server.use(http.get("/api/threads", () => HttpResponse.json(three)));
    vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
      return this.closest("article")?.textContent.includes("3 件目") === true ? 400 : 0;
    });
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(1000);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
    renderRoute("/?panel=comments&thread=TH-1");
    const latest = (await screen.findByText("3 件目")).closest("article");
    await waitFor(() => expect(latest).toHaveFocus());
    const list = latest?.closest("ol") as HTMLOListElement;
    // 書き込みの高さの変化で並びの位置がずれた状態にする
    list.scrollTop = 100;
    operate();
    // 実行
    observers.notify(latest?.closest("li") as Element);
    // 検証
    expect(list.scrollTop).toBe(expected);
  });

  // 書き込みの ID のリンクで開いたときは最新の書き込みへ移らない（正常系）
  test("thread_view_when_open_post", async () => {
    // 準備
    const three = {
      threads: [
        {
          ...unseen.threads[0],
          posts: [
            { id: "TH-1-1", author: "ai", body: "1 件目", created: "2026-11-01T00:00:00+00:00", seen: true },
            { id: "TH-1-2", author: "user", body: "2 件目", created: "2026-11-02T00:00:00+00:00", seen: true },
            { id: "TH-1-3", author: "ai", body: "3 件目", created: "2026-11-03T00:00:00+00:00", seen: true },
          ],
        },
      ],
    };
    server.use(http.get("/api/threads", () => HttpResponse.json(three)));
    requestPost("TH-1-2");
    // 実行
    renderRoute("/?panel=comments&thread=TH-1");
    const second = (await screen.findByText("2 件目")).closest("article");
    second?.focus();
    // 検証
    await new Promise((resolve) => { requestAnimationFrame(() => { requestAnimationFrame(resolve); }); });
    expect(second).toHaveFocus();
    expect(second?.closest("ol")?.scrollTop).toBe(0);
  });

  // 開いたままのスレッドで書き込みへ移り終えたら記録を削除し、次に開き直したときは最新の書き込みへ移る（正常系）
  test("thread_view_when_reveal_post_clears_request", async () => {
    // 準備
    server.use(http.get("/api/threads", () => HttpResponse.json(unseen)), http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-1", seen: ["TH-1-1"] })));
    renderRoute("/?panel=comments&thread=TH-1");
    await screen.findByText("どちらにしますか");
    // jsdom は scrollIntoView を持たないため、呼び出しだけを受ける
    HTMLElement.prototype.scrollIntoView = vi.fn();
    // 実行（開いたままのスレッドの書き込みの ID のリンク）
    requestPost("TH-1-1");
    revealPost("TH-1-1");
    // 検証
    expect(takeRequestedPost("TH-1")).toBeNull();
  });

  // CLAUDE.md へ向けたスレッドの向けた先はファイル名にし、一覧にあれば押せる（正常系）
  test.each([
    { name: "local", target: "local-rule", file: "CLAUDE.local.md", rule: "local" },
    { name: "ancestor", target: VIDEO_TARGET, file: "CLAUDE.md", rule: "video" },
    { name: "not_applied", target: "claude-md:/x/rules.md", file: "rules.md", rule: null },
  ])("thread_view_when_claude_md ($name)", async ({ target, file, rule }) => {
    // 準備
    const targeted = { threads: [{ ...unseen.threads[0], id: "TH-7", target, target_title: file }] };
    server.use(http.get("/api/threads", () => HttpResponse.json(targeted)), http.post("/api/threads/:id/seen", () => HttpResponse.json({ id: "TH-7", seen: ["TH-1-1"] })));
    renderRoute("/?panel=comments&thread=TH-7");
    await screen.findByText("どちらにしますか");
    const name = new RegExp(`^${file}`);
    if (rule === null) {
      // 検証（一覧に無い）
      await waitFor(() => { expect(screen.queryByRole("button", { name })).toBeNull(); });
      expect(screen.getByText(file)).toBeInTheDocument();
      return;
    }
    // 実行
    await waitFor(() => { expect(screen.getByRole("button", { name })).toBeEnabled(); });
    await userEvent.click(screen.getByRole("button", { name }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("rule")).toBe(rule); });
  });
});
