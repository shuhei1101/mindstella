import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { connectEvents } from "@/shared/adapters/events-client";
import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { formatElapsed, VOICE_TEXT } from "@/shared/core/voice";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { showFavoriteFailure } from "@/shared/stores/favorite-notice-store";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { type Prefs, readPrefs, writePrefs } from "@/shared/stores/prefs-store";
import { markRead, prune } from "@/shared/stores/read-changes-store";
import { useRefreshHoldStore } from "@/shared/stores/refresh-hold-store";
import { useRightEntryStore } from "@/shared/stores/right-entry-store";
import { readListPages, writeListPages } from "@/shared/stores/screen-state-store";
import { readVoiceState, resetVoiceStore } from "@/shared/stores/voice-store";
import { FakeEventSource } from "@/testing/fake-event-source";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { persistedRecording } from "@/testing/fake-voice-persist";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { CLAUDE_MD_FILES } from "@/testing/msw/claude-md";
import { stubEdits, stubRecords } from "@/testing/msw/fixtures";
import { RECORDS, SESSION_REPLY } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";

import shellClasses from "@/app/preview-shell.module.css";
import minimapClasses from "@/shared/components/diff-minimap.module.css";
import { waitLimitMs } from "@/shared/core/wait-limits";

/** 上のフォルダの CLAUDE.md（一覧の `id` は `video`）の向け先と、保存待ちの編集 */
const VIDEO_TARGET = CLAUDE_MD_FILES.find((file) => file.id === "video")?.target ?? "";
const CLAUDE_MD_EDIT = { id: "E-1", target: VIDEO_TARGET, op: "set", key: "body", value: "| 対象 |\n", before: null, base: null, created: "2026-11-01T00:00:00+00:00" };

/** CLAUDE.md のペインの読み上げの名前 */
const PANE = "CLAUDE.md のペイン";

// ボードは mdmark の `<mdmark-view>` で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

// 録音を端末に残すモジュール（既定は残っている録音が無い）
const persist = vi.hoisted(() => ({ beginPersist: vi.fn(), listPersisted: vi.fn(), loadPersistedAudio: vi.fn(), removePersisted: vi.fn() }));
vi.mock("@/shared/adapters/voice-persist", async (original) => ({ ...(await original<object>()), ...persist }));

beforeEach(() => {
  persist.beginPersist.mockReset().mockResolvedValue(null);
  persist.listPersisted.mockReset().mockResolvedValue([]);
  persist.loadPersistedAudio.mockReset().mockResolvedValue(new Blob(["abc"], { type: "audio/webm;codecs=opus" }));
  persist.removePersisted.mockReset().mockResolvedValue(undefined);
});

afterEach(() => {
  document.body.querySelector("#mindmap-data")?.remove();
  resetEmbeddedDataForTest();
  useRefreshHoldStore.setState({ focused: false, pending: false, heldElement: null, anchor: null });
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

/** 音声入力を使用できる状態にする */
const enableVoice = (): void => {
  installFakeMedia();
  installFakeWakeLock();
  server.use(http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })));
};

/** 一覧のカードを押す */
const clickCard = async (id: string): Promise<void> => {
  await waitFor(() => { expect(document.querySelector(`[data-card="${id}"]`)).not.toBeNull(); });
  await userEvent.click(document.querySelector<HTMLElement>(`[data-card="${id}"]`) as HTMLElement);
};

/** 「CLAUDE.md」タブの一覧の行 */
const claudeMdRow = async (id: string): Promise<HTMLElement> =>
  waitFor(() => {
    const row = document.querySelector<HTMLElement>(`[data-claude-md="${id}"]`);
    if (row === null) throw new Error("一覧の行が無い");
    return row;
  });

/** 「CLAUDE.md」タブを開き、一覧の行を押す */
const openClaudeMd = async (id: string): Promise<void> => {
  await userEvent.click(within(await screen.findByRole("navigation", { name: "項目の種類" })).getByRole("link", { name: /^CLAUDE\.md/ }));
  await userEvent.click(await claudeMdRow(id));
};

describe("PreviewShell", () => {
  // tab の画面を描く（正常系）
  test("preview_shell", async () => {
    // 実行
    renderRoute("/?tab=tasks");
    // 検証
    expect(await screen.findByRole("group", { name: "表示形式" })).toBeInTheDocument();
    await waitFor(() => { expect(document.querySelector('[data-card="T-1"]')).not.toBeNull(); });
  });

  // id で詳細パネルを重ねる（正常系）
  test("preview_shell_when_item", async () => {
    // 実行
    renderRoute("/?tab=tasks&id=T-1");
    // 検証
    expect(await screen.findByRole("complementary", { name: /詳細/ })).toBeInTheDocument();
  });

  // full で全画面にする（正常系）
  test("preview_shell_when_full", async () => {
    // 実行
    renderRoute("/?tab=tasks&id=T-1&full=1");
    // 検証
    expect(await screen.findByRole("dialog", { name: /T-1の題/ })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: /詳細/ })).not.toBeInTheDocument();
  });

  // 詳細パネルと全画面を行き来しても選んだタブを保ち、閉じるか項目を移ると本文に戻す（正常系）
  test.each([
    { name: "そのまま", after: async (): Promise<void> => {}, expected: "関連" },
    {
      name: "閉じて開き直す",
      after: async (): Promise<void> => {
        await userEvent.click(screen.getByRole("button", { name: "詳細を閉じる" }));
        await clickCard("T-1");
      },
      expected: "本文",
    },
    {
      name: "T-2 を開く",
      after: async (): Promise<void> => {
        await clickCard("T-2");
      },
      expected: "本文",
    },
  ])("preview_shell_when_detail_tab ($name)", async ({ after, expected }) => {
    // 準備
    stubRecords({ tasks: [{ id: "T-1", title: "T-1の題", status: "進行中" }, { id: "T-2", title: "T-2の題", status: "進行中" }] });
    renderRoute("/?tab=tasks&id=T-1");
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    const tabOf = ({ root, name }: { root: HTMLElement; name: string }): HTMLElement => within(within(root).getByRole("group", { name: "詳細の表示" })).getByRole("button", { name });
    // 実行
    await userEvent.click(tabOf({ root: panel, name: "関連" }));
    await userEvent.click(within(panel).getByRole("button", { name: "全画面表示" }));
    const dialog = await screen.findByRole("dialog", { name: /T-1の題/ });
    // 検証
    expect(tabOf({ root: dialog, name: "関連" })).toHaveAttribute("aria-pressed", "true");
    // 実行
    await userEvent.click(within(dialog).getByRole("button", { name: "元の大きさに戻す" }));
    await after();
    // 検証
    const reopened = await screen.findByRole("complementary", { name: /詳細/ });
    expect(tabOf({ root: reopened, name: expected })).toHaveAttribute("aria-pressed", "true");
  });

  // 設定の画面を開く（正常系）
  test("preview_shell_when_settings", async () => {
    // 実行
    renderRoute("/?tab=settings");
    // 検証
    expect(await screen.findByRole("heading", { name: "設定", level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { current: "page" })).not.toBeInTheDocument();
  });

  // 一覧の画面の名前を読み上げ用の見出しに描く（正常系）
  test.each([
    { tab: "tasks", name: "タスク" },
    { tab: "decisions", name: "検討事項" },
    { tab: "docs", name: "資料" },
    { tab: "research", name: "調査" },
  ])("preview_shell_when_heading ($tab)", async ({ tab, name }) => {
    // 実行
    renderRoute(`/?tab=${tab}`);
    // 検証
    const heading = await within(await screen.findByRole("main")).findByRole("heading", { name, level: 1 });
    expect(heading).toHaveClass(shellClasses.heading);
  });

  // 記録に合わない値を除外する（正常系）
  test("preview_shell_when_search_mismatched", async () => {
    // 実行
    renderRoute("/?tab=tasks&view=cards&id=T-99");
    // 検証
    await waitFor(() => { expect(window.location.search).toBe("?tab=tasks"); });
  });
  // コメントの一覧を開く（正常系）
  test("preview_shell_when_comments", async () => {
    // 準備
    renderRoute("/?tab=tasks");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: /コメント/ }));
    // 検証
    expect(await screen.findByRole("dialog", { name: "コメント" })).toBeInTheDocument();
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("panel")).toBe("comments"); });
  });

  // 表示の設定を開く（正常系）
  test("preview_shell_when_display", async () => {
    // 実行
    renderRoute("/?panel=display");
    // 検証
    expect(await screen.findByRole("dialog", { name: "表示の設定" })).toBeInTheDocument();
  });

  // トップバーの高さを CSS 変数に書き込む（正常系）
  test("preview_shell_when_topbar_height", async () => {
    // 準備（観測している要素ごとに、通知する関数を記録する）
    const observers: { callback: ResizeObserverCallback; targets: Element[] }[] = [];
    class FakeResizeObserver {
      private readonly entry: { callback: ResizeObserverCallback; targets: Element[] };
      constructor(callback: ResizeObserverCallback) {
        this.entry = { callback, targets: [] };
        observers.push(this.entry);
      }
      observe(target: Element): void {
        this.entry.targets.push(target);
      }
      unobserve(): void {}
      disconnect(): void {
        this.entry.targets = [];
      }
    }
    vi.stubGlobal("ResizeObserver", FakeResizeObserver);
    // トップバーを包む要素の高さを変えて通知する
    const resize = (height: number): void => {
      const banner = screen.getByRole("banner");
      for (const observer of observers) {
        const targets = observer.targets.filter((target) => target.contains(banner));
        if (targets.length === 0) continue;
        const entries = targets.map((target) => {
          vi.spyOn(target, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 1280, height));
          return { target, contentRect: new DOMRect(0, 0, 1280, height), borderBoxSize: [{ blockSize: height, inlineSize: 1280 }], contentBoxSize: [{ blockSize: height, inlineSize: 1280 }], devicePixelContentBoxSize: [] };
        });
        act(() => {
          observer.callback(entries, observer as unknown as ResizeObserver);
        });
      }
    };
    const topbarHeight = (): string => document.documentElement.style.getPropertyValue("--topbar-height");
    const { unmount } = renderRoute("/?tab=tasks");
    await screen.findByRole("group", { name: "表示形式" });
    // 実行
    resize(52);
    // 検証
    await waitFor(() => { expect(topbarHeight()).toBe("52px"); });
    // 実行
    resize(96);
    // 検証
    await waitFor(() => { expect(topbarHeight()).toBe("96px"); });
    // 実行
    unmount();
    // 検証
    expect(topbarHeight()).toBe("");
  });

  // 削除したネットワーク・検討事項のマップを指す URL は概要・ボードで開く（正常系）
  test.each([
    { name: "graph", url: "/?tab=graph", search: "" },
    { name: "map", url: "/?tab=decisions&view=map", search: "?tab=decisions" },
  ])("preview_shell_when_removed_view ($name)", async ({ url, search }) => {
    // 実行
    renderRoute(url);
    // 検証
    await waitFor(() => { expect(window.location.search).toBe(search); });
    expect(screen.queryByRole("link", { name: /ネットワーク/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "マップ" })).not.toBeInTheDocument();
  });

  // 検索の結果から項目を開く（正常系）
  test("preview_shell_when_search", async () => {
    // 準備
    stubRecords({ changes: { last_seq: 1, sets: [{ id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "", until_seq: 1, added: ["D-1"], changed: [], removed: [] }], pending: { added: [], changed: [] } } });
    renderRoute("/?tab=tasks&search=1&q=D-1%E3%81%AE%E9%A1%8C&diff=V-1");
    const before = window.history.length;
    // 実行
    await userEvent.click(await screen.findByRole("option", { name: /D-1の題/ }));
    // 検証
    await waitFor(() => { expect(window.location.search).toBe("?tab=decisions&id=D-1&diff=V-1"); });
    expect(screen.queryByRole("dialog", { name: /検索/ })).not.toBeInTheDocument();
    expect(window.history.length).toBe(before + 1);
  });

  // 全体の検索の絞り込みの候補を選ぶ（正常系）
  test("preview_shell_when_search_filter_candidate", async () => {
    // 準備
    stubRecords({ docs: [{ id: "A-1", title: "資料 1", status: "確認中", tags: [{ name: "画面" }] }, { id: "A-2", title: "資料 2", status: "確認中", tags: [{ name: "画面" }, { name: "廃止" }] }] });
    renderRoute("/?tab=docs&search=1&q=%E5%BB%83");
    const before = window.history.length;
    // 実行
    await userEvent.click(await screen.findByRole("option", { name: /タグ = 廃止/ }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("f.tags")).toBe("廃止"); });
    expect(new URLSearchParams(window.location.search).get("search")).toBeNull();
    expect(new URLSearchParams(window.location.search).get("q")).toBeNull();
    expect(screen.queryByRole("dialog", { name: /検索/ })).not.toBeInTheDocument();
    expect(window.history.length).toBe(before + 1);
  });

  // 同じ画面の項目も履歴に追加して詳細パネルを開く（正常系）
  test("preview_shell_when_search_same_tab", async () => {
    // 準備
    renderRoute("/?tab=decisions&view=table&search=1&q=D-1%E3%81%AE%E9%A1%8C");
    const before = window.history.length;
    // 実行
    await userEvent.click(await screen.findByRole("option", { name: /D-1の題/ }));
    // 検証
    await waitFor(() => { expect(window.location.search).toBe("?tab=decisions&id=D-1"); });
    expect(window.history.length).toBe(before + 1);
  });

  // 「外部」タブに外部の資料を並べ、検索から外部の資料を開くと「外部」タブへ移る（正常系）
  test("preview_shell_when_external_tab", async () => {
    // 準備
    sessionStorage.clear();
    const docs = [{ id: "A-1", title: "作った資料", status: "下書き" }, { id: "A-2", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } }];
    stubRecords({ docs });
    // 実行（「外部」タブを開く）
    const { unmount } = renderRoute("/?tab=external&view=table");
    // 検証
    const main = await screen.findByRole("main");
    expect(await within(main).findByRole("cell", { name: "外部の資料" })).toBeInTheDocument();
    expect(within(main).queryByRole("cell", { name: "作った資料" })).toBeNull();
    expect(within(main).getByRole("heading", { level: 1 })).toHaveTextContent("外部");
    const tabs = within(screen.getByRole("navigation", { name: "項目の種類" })).getAllByRole("link").map((link) => [link.getAttribute("data-tab"), link.textContent]);
    const docsAt = tabs.findIndex(([key]) => key === "docs");
    expect(tabs.slice(docsAt, docsAt + 2)).toEqual([["docs", "資料1"], ["external", "外部1"]]);
    unmount();
    // 実行（全体の検索から外部の資料を開く）
    renderRoute("/?tab=decisions&search=1&q=%E5%A4%96%E9%83%A8%E3%81%AE%E8%B3%87%E6%96%99");
    await userEvent.click(await screen.findByRole("option", { name: /外部の資料/ }));
    // 検証
    await waitFor(() => { expect(window.location.search).toBe("?tab=external&id=A-2"); });
  });

  // 資料と外部の画面を移ると、一覧の要素を作り直す（正常系）
  test("preview_shell_when_docs_to_external", async () => {
    // 準備
    stubRecords({ docs: [{ id: "A-1", title: "作った資料", status: "下書き" }, { id: "A-2", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } }] });
    renderRoute("/?tab=docs");
    const listOf = async (id: string): Promise<HTMLElement | null> => {
      await waitFor(() => { expect(document.querySelector(`[data-card="${id}"]`)).not.toBeNull(); });
      return document.querySelector<HTMLElement>(`[data-card="${id}"]`)?.parentElement ?? null;
    };
    const docsList = await listOf("A-1");
    // 実行
    await userEvent.click(within(screen.getByRole("navigation", { name: "項目の種類" })).getByRole("link", { name: /^外部/ }));
    // 検証
    expect(await listOf("A-2")).not.toBe(docsList);
  });

  // タブを既定か上書きの順に並べる（正常系）
  test.each([
    { name: "default", prefs: {}, expected: ["overview", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"] },
    { name: "override", prefs: { tabOrder: ["logs", "external"] }, expected: ["overview", "logs", "external", "decisions", "docs", "claude-md", "tasks", "research", "terms", "notes"] },
    { name: "docs_hidden", prefs: { tabOrder: ["logs", "external"], kinds: ["decisions", "tasks", "research", "terms", "notes", "logs"] }, expected: ["overview", "logs", "decisions", "claude-md", "tasks", "research", "terms", "notes"] },
  ] satisfies { name: string; prefs: Partial<Prefs>; expected: string[] }[])("preview_shell_when_tab_order ($name)", async ({ prefs, expected }) => {
    // 準備
    writePrefs(prefs);
    // 実行
    renderRoute("/");
    // 検証
    const bar = await screen.findByRole("navigation", { name: "項目の種類" });
    expect(within(bar).getAllByRole("link").map((link) => link.getAttribute("data-tab"))).toEqual(expected);
    writePrefs({ tabOrder: null, kinds: null });
  });

  // 外部の資料を開いたまま「資料」のタブへ移れ、同じ資料をコメントの向けた先から開き直すと「外部」のタブに戻る（正常系）
  test("preview_shell_when_tab_picked", async () => {
    // 準備
    window.innerWidth = 1440;
    sessionStorage.clear();
    stubRecords({ docs: [{ id: "A-1", title: "作った資料", status: "下書き" }, { id: "A-2", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } }] });
    const thread = { id: "TH-1", status: "open", summary: "外部の資料の相談", tags: [], target: "A-2", target_title: "外部の資料", loc: null, events: [], keep: null, posts: [{ id: "TH-1-1", author: "ai", body: "質問", created: "2026-11-01T00:00:00+00:00", seen: true }] };
    server.use(http.get("*/api/threads", () => HttpResponse.json({ threads: [thread] })));
    renderRoute("/?tab=external&id=A-2&panel=comments&thread=TH-1");
    const params = (): (string | null)[] => ["tab", "id"].map((key) => new URLSearchParams(window.location.search).get(key));
    const comments = await screen.findByRole("dialog", { name: "コメント" });
    const target = await within(comments).findByRole("button", { name: /外部の資料/ });
    // 実行（「資料」のタブを押す）
    await userEvent.click(within(screen.getByRole("navigation", { name: "項目の種類" })).getByRole("link", { name: /^資料/ }));
    // 検証
    await waitFor(() => { expect(document.querySelector('[data-card="A-1"]')).not.toBeNull(); });
    expect(params()).toEqual(["docs", "A-2"]);
    expect(screen.getByRole("complementary", { name: /詳細/ })).toBeInTheDocument();
    // 実行（同じ資料を開き直す）
    await userEvent.click(target);
    // 検証
    await waitFor(() => { expect(params()).toEqual(["external", "A-2"]); });
  });

  // 外部の資料を開いたまま「資料」のタブを押した後に一覧の資料を開くと、開いた資料の詳細へ移る（正常系）
  test("preview_shell_when_item_opened_after_tab_picked", async () => {
    // 準備
    sessionStorage.clear();
    stubRecords({ docs: [{ id: "A-1", title: "作った資料", status: "下書き" }, { id: "A-2", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/a.md" } }] });
    renderRoute("/?tab=external&id=A-2");
    await screen.findByRole("complementary", { name: /詳細/ });
    await userEvent.click(within(screen.getByRole("navigation", { name: "項目の種類" })).getByRole("link", { name: /^資料/ }));
    // 実行
    await userEvent.click(await within(screen.getByRole("main")).findByRole("button", { name: "作った資料" }));
    // 検証
    await waitFor(() => { expect(window.location.search).toBe("?tab=docs&id=A-1"); });
    expect(await screen.findByRole("complementary", { name: /作った資料|詳細/ })).toHaveTextContent("作った資料");
    expect(window.location.search).toBe("?tab=docs&id=A-1");
  });

  // 表示しない種類の項目は概要で開く（正常系）
  test("preview_shell_when_search_hidden_kind", async () => {
    // 準備
    stubRecords({ settings: { ...RECORDS.settings, display: { visible_kinds: ["decisions", "tasks"] } }, notes: [{ id: "N-1", title: "N-1のメモ" }] });
    renderRoute("/?tab=tasks&search=1&q=N-1%E3%81%AE%E3%83%A1%E3%83%A2");
    // 実行
    await userEvent.click(await screen.findByRole("option", { name: /N-1のメモ/ }));
    // 検証
    await waitFor(() => { expect(window.location.search).toBe("?id=N-1"); });
    expect(await screen.findByRole("complementary", { name: /詳細/ })).toBeInTheDocument();
  });

  // 録音中にほかの画面へ移り、トップバーから録音中の入力欄へ戻る（正常系）
  test("preview_shell_when_voice", async () => {
    // 準備
    enableVoice();
    renderRoute("/?tab=tasks&id=T-1");
    await userEvent.click(await screen.findByRole("button", { name: "音声で入力" }));
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /^コメント（/ }));
    expect(await screen.findByRole("dialog", { name: "コメント" })).toBeInTheDocument();
    const voice = screen.getByRole("button", { name: /^音声入力中（T-1 へのコメント）/ });
    await userEvent.click(voice);
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("id")).toBe("T-1"); });
    expect(new URLSearchParams(window.location.search).get("panel")).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "挿入" })).toHaveFocus());
  });

  // 録音が途切れたら通知し、「入力欄を開く」でその入力欄を開く（異常系）
  test("preview_shell_when_voice_stalled", async () => {
    // 準備
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime.bind(vi) });
    enableVoice();
    renderRoute("/?tab=tasks&id=T-1");
    await user.click(await screen.findByRole("button", { name: "音声で入力" }));
    await screen.findByRole("button", { name: /^音声入力中（T-1 へのコメント）/ });
    // 実行: 断片が届かないまま待つ
    act(() => { vi.advanceTimersByTime(waitLimitMs("recording_sec")); });
    // 検証
    const elapsed = readVoiceState().session?.elapsed ?? -1;
    const text = VOICE_TEXT.stalled({ label: "T-1 へのコメント", elapsed: formatElapsed(elapsed) });
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^音声入力中/ })).toBeNull();
    expect(screen.getByRole("button", { name: "入力欄を開く" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "閉じる" })).toBeNull();
    // 実行: コメントの一覧を開いてから「入力欄を開く」
    await user.click(screen.getByRole("button", { name: /^コメント（/ }));
    expect(await screen.findByRole("dialog", { name: "コメント" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "入力欄を開く" }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("id")).toBe("T-1"); });
    expect(new URLSearchParams(window.location.search).get("panel")).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "挿入" })).toHaveFocus());
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  // 録音中に行き先の項目が無くなったら録音を捨ててバーを出す（正常系）
  test("preview_shell_when_voice_target_removed", async () => {
    // 準備
    enableVoice();
    const view = renderRoute("/?tab=tasks&id=T-1");
    await userEvent.click(await screen.findByRole("button", { name: "音声で入力" }));
    await screen.findByRole("button", { name: /^音声入力中（T-1 へのコメント）/ });
    stubRecords({ tasks: [] });
    // 実行
    await act(() => view.queryClient.invalidateQueries());
    // 検証
    expect(await screen.findByText("T-1 が削除されたため、録音を破棄しました。")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^音声入力中/ })).toBeNull();
  });
  // 修正の入力で録音中にトップバーから戻ると修正の入力のまま開き、コメントが無くなって再読み込みすると録音を捨てる（正常系）
  test("preview_shell_when_review_voice", async () => {
    // 準備
    enableVoice();
    const items = [{ id: "C-1", thread: null, target: "T-1", target_title: "T-1の題", loc: null, body: "確認: ", created: "2026-11-01T00:01:00+00:00" }];
    server.use(http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })));
    const view = renderRoute("/?panel=comments&review=1");
    await userEvent.click(await screen.findByRole("button", { name: "T-1 へのコメントを修正" }));
    const edit = (await screen.findByRole("textbox", { name: "T-1 へのコメントの本文" })).closest("form");
    if (edit === null) throw new Error("修正の入力が無い");
    await userEvent.click(within(edit).getByRole("button", { name: "音声で入力" }));
    await userEvent.click(screen.getByRole("button", { name: "戻る" }));
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: /^音声入力中（T-1 へのコメントの修正）/ }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("review")).toBe("1"); });
    await waitFor(() => expect(screen.getByRole("button", { name: "挿入" })).toHaveFocus());
    // 準備
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: [], drafts: [] })));
    // 実行
    await act(() => view.queryClient.invalidateQueries());
    // 検証
    expect(await screen.findByText("C-1 が削除されたため、録音を破棄しました。")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^音声入力中/ })).toBeNull();
  });

  // 文字起こし中にトップバーから戻ると、入力欄へフォーカスを移す（正常系）
  test("preview_shell_when_voice_transcribing", async () => {
    // 準備
    enableVoice();
    const items = [{ id: "C-1", thread: null, target: "T-1", target_title: "T-1の題", loc: null, body: "確認: ", created: "2026-11-01T00:01:00+00:00" }];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.post("/api/transcriptions", () => new Promise<Response>(() => {})),
    );
    renderRoute("/?panel=comments&review=1");
    await userEvent.click(await screen.findByRole("button", { name: "T-1 へのコメントを修正" }));
    const edit = (await screen.findByRole("textbox", { name: "T-1 へのコメントの本文" })).closest("form");
    if (edit === null) throw new Error("修正の入力が無い");
    await userEvent.click(within(edit).getByRole("button", { name: "音声で入力" }));
    await userEvent.click(await within(edit).findByRole("button", { name: "修正" }));
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: /^文字起こし中（T-1 へのコメントの修正）/ }));
    // 検証
    await waitFor(() => expect(screen.getByRole("textbox", { name: "T-1 へのコメントの本文" })).toHaveFocus());
  });

  // 入力中に書き換わったら保留し、離れたら反映する（正常系）
  test("preview_shell_when_records_changed_while_typing", async () => {
    // 準備
    const view = renderRoute("/?tab=tasks&id=T-1");
    const close = connectEvents(view.queryClient);
    const input = await screen.findByRole("textbox", { name: /T-1 へのコメント/ });
    await userEvent.type(input, "途中まで");
    stubRecords({ tasks: [...RECORDS.tasks, { id: "T-2", title: "T-2の題", status: "未着手" }] });
    // 実行
    act(() => FakeEventSource.last?.emit({ type: "changed" }));
    // 検証
    await waitFor(() => { expect(FakeEventSource.last).not.toBeNull(); });
    // 更新のボタンのツールチップ（読み上げから除外した要素）の文言はバーに数えない
    expect(screen.queryByText(/更新があります/, { ignore: "[aria-hidden='true'] *" })).toBeNull();
    expect(document.querySelector('[data-card="T-2"]')).toBeNull();
    // 実行
    await userEvent.click(screen.getByRole("group", { name: "表示形式" }));
    // 検証
    await waitFor(() => { expect(document.querySelector('[data-card="T-2"]')).not.toBeNull(); });
    expect(screen.getByRole("textbox", { name: /T-1 へのコメント/ })).toHaveValue("途中まで");
    close();
  });

  // 再読み込みで入力欄を作り直さない（正常系）
  test("preview_shell_when_records_changed", async () => {
    // 準備
    const view = renderRoute("/?tab=tasks&id=T-1");
    const close = connectEvents(view.queryClient);
    const input = await screen.findByRole("textbox", { name: /T-1 へのコメント/ });
    await userEvent.type(input, "途中まで");
    await userEvent.click(screen.getByRole("group", { name: "表示形式" }));
    stubRecords({ tasks: [...RECORDS.tasks, { id: "T-2", title: "T-2の題", status: "未着手" }] });
    // 実行
    act(() => FakeEventSource.last?.emit({ type: "changed" }));
    // 検証
    await waitFor(() => { expect(document.querySelector('[data-card="T-2"]')).not.toBeNull(); });
    const after = screen.getByRole("textbox", { name: /T-1 へのコメント/ });
    expect(after).toBe(input);
    expect(after).toHaveValue("途中まで");
    close();
  });

  // 配る書き出しは書き込む操作を出さない（正常系）
  test("preview_shell_when_embedded", async () => {
    // 準備
    const data = document.createElement("script");
    data.type = "application/json";
    data.id = "mindmap-data";
    data.textContent = JSON.stringify(RECORDS);
    document.body.append(data);
    // 実行
    renderRoute("/x/export.html#/?tab=tasks&id=T-1&panel=display");
    // 検証
    const panel = await screen.findByRole("complementary", { name: /詳細/ });
    expect(await screen.findByText("表示する種類と並び順")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^コメント/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^保存待ち/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "タスクの項目を追加" })).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "編集する" })).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /確認済み/ })).not.toBeInTheDocument();
    expect(within(panel).queryByRole("textbox")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "T-1 のコメントの一覧を開く" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "ワークスペースの既定にする" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "設定を編集する" })).not.toBeInTheDocument();
  });
  // コメントの一覧から開いた詳細パネルだけをグレーアウトの上に出す（正常系）
  test("preview_shell_when_detail_from_comments", async () => {
    // 準備
    window.innerWidth = 1440;
    stubRecords({ tasks: [{ id: "T-1", title: "T-1の題", status: "未着手" }] });
    const thread = { id: "TH-1", status: "open", summary: "T-1 の相談", tags: [], target: "T-1", target_title: "T-1の題", loc: null, events: [], keep: null, posts: [{ id: "TH-1-1", author: "ai", body: "質問", created: "2026-11-01T00:00:00+00:00", seen: true }] };
    server.use(http.get("*/api/threads", () => HttpResponse.json({ threads: [thread] })));
    renderRoute("/?tab=tasks&panel=comments&thread=TH-1");
    const comments = await screen.findByRole("dialog", { name: "コメント" });
    // 実行
    await userEvent.click(await within(comments).findByRole("button", { name: /T-1の題/ }));
    // 検証
    const detail = await screen.findByRole("complementary", { name: /詳細/ });
    expect(detail).toHaveAttribute("data-raised");
    expect(screen.getByRole("dialog", { name: "コメント" })).not.toHaveAttribute("aria-modal", "true");
  });

  // ピン止めしたコメントの一覧と重なる詳細パネルは、最後に操作した側を前に出す（正常系）
  test.each([
    { name: "ピン止めしている", pinned: true },
    { name: "ピン止めしていない", pinned: false },
  ])("preview_shell_when_detail_overlaps_left: $name", async ({ pinned }) => {
    // 準備
    window.innerWidth = 1440;
    if (pinned) writePrefs({ commentsPinned: true });
    stubRecords({ tasks: [{ id: "T-1", title: "T-1の題", status: "未着手", body: "docs/T-1.md" }], bodies: { "docs/T-1.md": "T-1の本文" } });
    renderRoute("/?tab=tasks&panel=comments&id=T-1");
    const detail = await screen.findByRole("complementary", { name: /詳細/ });
    const comments = await screen.findByRole("dialog", { name: "コメント" });
    // 実行
    fireEvent.pointerDown(await within(detail).findByText("T-1の本文"));
    const afterDetail = detail.dataset["layer"];
    fireEvent.pointerDown(comments);
    // 検証
    if (pinned) {
      expect(afterDetail).toBe("front");
      await waitFor(() => expect(detail).toHaveAttribute("data-layer", "back"));
    } else {
      expect(detail).not.toHaveAttribute("data-layer");
    }
    writePrefs({ commentsPinned: null });
  });

  // 先に開いていた詳細パネルは、トップバーからコメントの一覧を開いても上に出さない（正常系）
  test("preview_shell_when_detail_before_comments", async () => {
    // 準備
    window.innerWidth = 1440;
    stubRecords({ tasks: [{ id: "T-1", title: "T-1の題", status: "未着手" }] });
    renderRoute("/?tab=tasks&id=T-1");
    const detail = await screen.findByRole("complementary", { name: /詳細/ });
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: /^コメント（/ }));
    // 検証
    expect(await screen.findByRole("dialog", { name: "コメント" })).toHaveAttribute("aria-modal", "true");
    expect(detail).not.toHaveAttribute("data-raised");
  });

  // 差分の表示の間、変更を持つ種類のタブにだけ点を付ける（正常系）
  test("preview_shell_when_tab_marked", async () => {
    // 準備
    const marker = "新規・変更・削除した項目があります";
    stubRecords({ changes: { last_seq: 1, sets: [{ id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 1, added: [], changed: ["D-1"] }], pending: { added: [], changed: [] } } });
    const view = renderRoute("/?tab=decisions&diff=V-1");
    // 検証
    await waitFor(() => expect(screen.getByRole("link", { name: /検討事項/ })).toHaveTextContent(marker));
    expect(screen.getByRole("link", { name: /概要/ })).not.toHaveTextContent(marker);
    expect(screen.getByRole("link", { name: /タスク/ })).not.toHaveTextContent(marker);
    // 実行（diff を除外して開き直す）
    view.unmount();
    renderRoute("/?tab=decisions");
    // 検証
    await screen.findByRole("link", { name: /検討事項/ });
    expect(screen.getByRole("link", { name: /検討事項/ })).not.toHaveTextContent(marker);
  });

  // 未読のまとまりの件数をトップバーに出し、書き換えの通知で増えたまとまりを加える（正常系）
  test("preview_shell_when_history_unread", async () => {
    // 準備（前のテストの既読を持ち越さない）
    prune({ workspace: "", ids: [] });
    const set = ({ id, seq }: { id: string; seq: number }) => ({ id, at: `2026-11-0${String(seq)}T00:00:00+00:00`, summary: `${String(seq)} 回目`, until_seq: seq, added: [], changed: ["D-1"] });
    stubRecords({ changes: { last_seq: 2, sets: [set({ id: "V-2", seq: 2 }), set({ id: "V-1", seq: 1 })], pending: { added: [], changed: [] } } });
    const view = renderRoute("/?tab=decisions");
    const close = connectEvents(view.queryClient);
    // 検証
    expect(await screen.findByRole("button", { name: "変更履歴（未読 2 件）" })).toBeInTheDocument();
    // 実行
    stubRecords({ changes: { last_seq: 3, sets: [set({ id: "V-3", seq: 3 }), set({ id: "V-2", seq: 2 }), set({ id: "V-1", seq: 1 })], pending: { added: [], changed: [] } } });
    act(() => FakeEventSource.last?.emit({ type: "changed" }));
    // 検証
    expect(await screen.findByRole("button", { name: "変更履歴（未読 3 件）" })).toBeInTheDocument();
    close();
  });

  // 記録に無いまとまりを既読から削除する（正常系）
  test("preview_shell_when_read_pruned", async () => {
    // 準備
    prune({ workspace: "", ids: [] });
    markRead({ workspace: "", ids: ["V-1", "V-9"] });
    stubRecords({ changes: { last_seq: 1, sets: [{ id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 1, added: [], changed: ["D-1"] }], pending: { added: [], changed: [] } } });
    // 実行
    renderRoute("/?tab=decisions");
    // 検証
    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem("mindmap-read-changes") ?? "{}") as { state?: { read?: Record<string, string[]> } };
      expect(Object.values(stored.state?.read ?? {})).toEqual([["V-1"]]);
    });
  });

  // 外枠をビューポートの高さに収め、外枠ではスクロールさせない（正常系）
  test("preview_shell_when_page_height", async () => {
    // 準備
    stubRecords({ docs: [{ id: "A-1", title: "A-1の題", status: "下書き", body: "docs/A-1.md" }], bodies: { "docs/A-1.md": "長い本文の行\n".repeat(200) } });
    // 実行
    renderRoute("/?tab=docs&id=A-1");
    await screen.findByRole("complementary", { name: /詳細/ });
    // 検証
    const shell = document.querySelector(`.${shellClasses.shell}`);
    expect(shell).not.toBeNull();
    expect(screen.getByRole("region", { name: "詳細の本文" })).toHaveClass(minimapClasses.body);
  });
  // セッションの状態をトップバーに出し、event: session で再取得する（正常系）
  test("preview_shell_when_session_status", async () => {
    // 準備
    server.use(http.get("*/api/session", () => HttpResponse.json({ status: "crashed", last_error: "空いたアカウントがありません。", waiting: 0, warnings: [], background_tasks: [], session_crons: [], unidentified: false })));
    const view = renderRoute("/?tab=overview");
    const close = connectEvents(view.queryClient);
    expect(await screen.findByText("MindStella のセッションを再起動できませんでした")).toBeInTheDocument();
    expect(screen.getByText("空いたアカウントがありません。")).toBeInTheDocument();
    server.use(http.get("*/api/session", () => HttpResponse.json({ status: "running", last_error: null, waiting: 0, warnings: [], background_tasks: [], session_crons: [], unidentified: false })));
    // 実行
    act(() => FakeEventSource.last?.emit({ type: "session" }));
    // 検証
    await waitFor(() => { expect(screen.queryByText("MindStella のセッションを再起動できませんでした")).toBeNull(); });
    close();
  });

  // セッションの状態のアイコンを出し、接続が切れている間は状態を取得できない表示にする（正常系）
  test("preview_shell_when_session_info", async () => {
    // 準備
    server.use(http.get("*/api/session", () => HttpResponse.json({ ...SESSION_REPLY, activity: "working" })));
    const view = renderRoute("/?tab=overview");
    const close = connectEvents(view.queryClient);
    act(() => FakeEventSource.last?.emit({ type: "open" }));
    expect(await screen.findByRole("button", { name: "セッションの状態: 作業中" })).toBeInTheDocument();
    // 実行
    act(() => FakeEventSource.last?.emit({ type: "error" }));
    // 検証
    expect(await screen.findByRole("button", { name: "セッションの状態: 状態を取得できません" })).toBeInTheDocument();
    act(() => FakeEventSource.last?.emit({ type: "open" }));
    expect(await screen.findByRole("button", { name: "セッションの状態: 作業中" })).toBeInTheDocument();
    close();
  });

  // 変更できなかった旨を画面の下に出して削除する（異常系）
  test("preview_shell_when_favorite_failed", async () => {
    // 準備
    renderRoute("/?tab=tasks");
    await waitFor(() => { expect(document.querySelector('[data-card="T-1"]')).not.toBeNull(); });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    // 実行
    act(() => { showFavoriteFailure("書き込めません"); });
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent("お気に入りを変更できませんでした。書き込めません");
    act(() => { vi.advanceTimersByTime(6000); });
    await waitFor(() => { expect(screen.queryByText("お気に入りを変更できませんでした。書き込めません")).toBeNull(); });
  });

  // 読み込み直した後に残っている録音の帯を出し、「入力欄を開く」でその入力欄を開く（正常系）
  test.each([true, false])("preview_shell_when_voice_restored (D-1 がある: %s)", async (exists) => {
    // 準備
    enableVoice();
    persist.listPersisted.mockResolvedValue([{ recording: persistedRecording(), release: vi.fn() }]);
    if (!exists) stubRecords({ decisions: RECORDS.decisions.filter((decision) => decision.id !== "D-1") });
    // 実行
    renderRoute("/?tab=decisions");
    // 検証
    if (!exists) {
      expect(await screen.findByRole("button", { name: "文字起こし" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "破棄" })).toBeInTheDocument();
      return;
    }
    expect(await screen.findByText(VOICE_TEXT.restorable({ label: "D-1 へのコメント", elapsed: "0:42" }))).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "入力欄を開く" }));
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("id")).toBe("D-1"); });
    await waitFor(() => expect(screen.getByRole("button", { name: "挿入" })).toHaveFocus());
  });

  /** D-1 と 2 つの CLAUDE.md へのレビュー中の書き込みを返却する */
  const stubReviewItems = (): void => {
    const created = "2026-11-01T00:01:00+00:00";
    const items = [
      { id: "C-1", thread: null, target: "D-1", target_title: "D-1の題", loc: null, body: "確認: ", created },
      { id: "C-2", thread: null, target: VIDEO_TARGET, target_title: "CLAUDE.md", loc: null, body: "表の列: ", created },
      { id: "C-3", thread: null, target: "local-rule", target_title: "CLAUDE.local.md", loc: null, body: "図の向き: ", created },
    ];
    server.use(http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })));
  };
  /** 名前のボタンを押す */
  const press = (name: string) => async (): Promise<void> => {
    await userEvent.click(await screen.findByRole("button", { name }));
  };
  /** 画面の中の「コメント」のタブのボタン */
  const commentsTab = async (area: HTMLElement): Promise<HTMLElement> => within(await within(area).findByRole("group", { name: "詳細の表示" })).getByRole("button", { name: /^コメント/ });
  /** 画面のレビュー中の書き込みを、修正の入力で録音する */
  const recordEdit = async ({ area, label }: { area: HTMLElement; label: string }): Promise<void> => {
    await userEvent.click(await commentsTab(area));
    await userEvent.click(await within(area).findByRole("button", { name: `${label}を修正` }));
    const edit = (await within(area).findByRole("textbox", { name: `${label}の本文` })).closest("form");
    if (edit === null) throw new Error("修正の入力が無い");
    await userEvent.click(within(edit).getByRole("button", { name: "音声で入力" }));
    await within(edit).findByRole("button", { name: "挿入" });
  };
  const D1_LABEL = "D-1 へのコメント";
  const LOCAL_LABEL = "CLAUDE.local.md へのコメント";
  const VIDEO_LABEL = "CLAUDE.md へのコメント";
  const DETAIL = { role: "complementary" as const, name: "詳細" };
  const RULE = { role: "complementary" as const, name: PANE };
  /** 開いている CLAUDE.md のペインを閉じて、CLAUDE.local.md のペインを開く */
  const openLocalRule = async (): Promise<void> => {
    await press("CLAUDE.md を閉じる")();
    await openClaudeMd("local");
    await screen.findByRole("heading", { name: "CLAUDE.local.md" });
  };

  // 録音を始めた画面の「コメント」のタブで、修正の入力を開く（正常系）
  test.each([
    { name: "panel", path: "/?tab=decisions&id=D-1", before: () => Promise.resolve(), screenOf: DETAIL, label: D1_LABEL, leave: press("詳細を閉じる"), rule: null },
    { name: "full", path: "/?tab=decisions&id=D-1&full=1", before: () => Promise.resolve(), screenOf: { role: "dialog" as const }, label: D1_LABEL, leave: press("元の大きさに戻す"), rule: null },
    { name: "other_item", path: "/?tab=decisions&id=D-1", before: () => Promise.resolve(), screenOf: DETAIL, label: D1_LABEL, leave: () => clickCard("D-3"), rule: null },
    { name: "local_rule", path: "/?rule=local", before: () => Promise.resolve(), screenOf: RULE, label: LOCAL_LABEL, leave: press("CLAUDE.local.md を閉じる"), rule: "local" },
    { name: "ancestor_rule", path: "/?rule=video", before: () => Promise.resolve(), screenOf: RULE, label: VIDEO_LABEL, leave: openLocalRule, rule: "video" },
    { name: "rule_full", path: "/?rule=video", before: press("全画面表示"), screenOf: { role: "dialog" as const }, label: VIDEO_LABEL, leave: press("元の大きさに戻す"), rule: "video" },
  ])("preview_shell_when_voice_opened ($name)", async ({ path, before, screenOf: { role, ...query }, label, leave, rule }) => {
    // 準備
    enableVoice();
    stubReviewItems();
    renderRoute(path);
    await before();
    await recordEdit({ area: await screen.findByRole(role, query), label });
    await leave();
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: new RegExp(`^音声入力中（${label}の修正）`) }));
    // 検証
    const area = await screen.findByRole(role, query);
    expect(new URLSearchParams(window.location.search).get("rule")).toBe(rule);
    expect(await commentsTab(area)).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => { expect(within(area).getByRole("button", { name: "挿入" })).toHaveFocus(); });
  });

  // 開いている画面のまま、残っている録音の修正の入力を開く（正常系）
  test("preview_shell_when_restored_on_same_screen", async () => {
    // 準備
    enableVoice();
    stubReviewItems();
    persist.listPersisted.mockResolvedValue([{ recording: persistedRecording({ key: "review:C-1", destination: { review: "C-1", thread: null, target: "D-1" }, label: `${D1_LABEL}の修正` }), release: vi.fn() }]);
    renderRoute("/?tab=decisions&id=D-1");
    const panel = await screen.findByRole(DETAIL.role, { name: DETAIL.name });
    expect(await commentsTab(panel)).toHaveAttribute("aria-pressed", "false");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "入力欄を開く" }));
    // 検証
    expect(await commentsTab(panel)).toHaveAttribute("aria-pressed", "true");
    expect(await within(panel).findByRole("textbox", { name: `${D1_LABEL}の本文` })).toHaveValue("確認: ");
    await waitFor(() => { expect(within(panel).getByRole("button", { name: "挿入" })).toHaveFocus(); });
  });

  // URL と保存待ちのパネルの行から、CLAUDE.md のペインを開く（正常系）
  test.each([
    { name: "local", path: "/?tab=tasks&rule=local", heading: "CLAUDE.local.md", rule: "local", fromPending: false },
    { name: "ancestor", path: "/?tab=tasks&rule=video", heading: "CLAUDE.md", rule: "video", fromPending: false },
    { name: "pending", path: "/?tab=tasks&panel=pending", heading: "CLAUDE.md", rule: "video", fromPending: true },
  ])("preview_shell_when_rule ($name)", async ({ path, heading, rule, fromPending }) => {
    // 準備
    stubEdits([CLAUDE_MD_EDIT]);
    // 実行
    renderRoute(path);
    if (fromPending) await press("上のフォルダ「video_creation/CLAUDE.md」を開く")();
    // 検証
    expect(await within(await screen.findByRole("complementary", { name: PANE })).findByRole("heading", { name: heading, level: 2 })).toBeInTheDocument();
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("rule")).toBe(rule); });
    expect(new URLSearchParams(window.location.search).has("panel")).toBe(false);
  });

  // 「CLAUDE.md」タブの一覧の行を押すと、そのペインを開く（正常系）
  test("preview_shell_when_claude_md_tab", async () => {
    // 準備
    renderRoute("/?tab=claude-md");
    // 実行
    await userEvent.click(await claudeMdRow("video"));
    // 検証
    expect(await screen.findByRole("complementary", { name: PANE })).toBeInTheDocument();
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("rule")).toBe("video"); });
    expect(await claudeMdRow("video")).toHaveAttribute("aria-current", "true");
  });

  // 「CLAUDE.md」のタブに、保存待ちの編集のマーカーを出す（正常系）
  test.each([
    { name: "none", edits: [], blocked: [], mark: undefined },
    { name: "pending", edits: [CLAUDE_MD_EDIT], blocked: [], mark: "pending" },
    { name: "blocked", edits: [CLAUDE_MD_EDIT], blocked: [{ id: "E-1", reason: "changed" as const, detail: "書き換わっています", refs: [] }], mark: "blocked" },
  ])("preview_shell_when_claude_md_tab_pending ($name)", async ({ edits, blocked, mark }) => {
    // 準備
    stubEdits(edits);
    useEditSessionStore.setState({ blocked });
    // 実行
    renderRoute("/?tab=tasks");
    // 検証
    await waitFor(() => { expect(document.querySelector('[data-tab="claude-md"]')).toHaveTextContent("6"); });
    await waitFor(() => { expect(document.querySelector<HTMLElement>('[data-tab="claude-md"] [data-kind]')?.dataset["kind"]).toBe(mark); });
    useEditSessionStore.setState({ blocked: [] });
  });

  // 配る書き出しでは、「CLAUDE.md」のタブとペインを出さない（正常系）
  test("preview_shell_when_claude_md_embedded", async () => {
    // 準備
    const element = document.createElement("script");
    element.type = "application/json";
    element.id = "mindmap-data";
    element.textContent = JSON.stringify(RECORDS);
    document.body.append(element);
    // 実行
    renderRoute("/?tab=claude-md&rule=local");
    // 検証
    const bar = await screen.findByRole("navigation", { name: "項目の種類" });
    await waitFor(() => { expect(bar.querySelector('[data-tab="overview"]')).toHaveAttribute("aria-current", "page"); });
    expect(bar.querySelector('[data-tab="claude-md"]')).toBeNull();
    expect(screen.queryByRole("complementary", { name: PANE })).toBeNull();
  });

  // 一覧を取得できない間は、録音を残して「CLAUDE.md」タブを開く（異常系）
  test.each([
    { name: "comment", recording: { key: `${VIDEO_TARGET}#`, destination: { target: VIDEO_TARGET, loc: null }, label: "CLAUDE.md へのコメント" } },
    { name: "edit", recording: { key: "review:C-2", destination: { review: "C-2", thread: null, target: VIDEO_TARGET }, label: "CLAUDE.md へのコメントの修正" } },
  ])("preview_shell_when_voice_claude_md_list_failed ($name)", async ({ recording }) => {
    // 準備
    enableVoice();
    stubReviewItems();
    persist.listPersisted.mockResolvedValue([{ recording: persistedRecording(recording), release: vi.fn() }]);
    let failing = true;
    server.use(
      http.get("*/api/claude-md", () =>
        failing
          ? HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })
          : HttpResponse.json({ files: CLAUDE_MD_FILES }),
      ),
    );
    renderRoute("/?tab=tasks");
    // 実行（一覧を取得できない間）
    await press("入力欄を開く")();
    // 検証
    const retry = await screen.findByRole("button", { name: "再試行" });
    await waitFor(() => { expect(retry).toHaveFocus(); });
    expect(new URLSearchParams(window.location.search).get("tab")).toBe("claude-md");
    expect(screen.getByRole("button", { name: "入力欄を開く" })).toBeInTheDocument();
    expect(persist.removePersisted).not.toHaveBeenCalled();
    // 実行（一覧を取得した後）
    failing = false;
    await userEvent.click(retry);
    await claudeMdRow("video");
    await press("入力欄を開く")();
    // 検証
    const pane = await screen.findByRole("complementary", { name: PANE });
    expect(new URLSearchParams(window.location.search).get("rule")).toBe("video");
    expect(await commentsTab(pane)).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => { expect(within(pane).getByRole("button", { name: "挿入" })).toHaveFocus(); });
  });

  // 残っている録音を参照する間に CLAUDE.md の一覧を取得した場合も、一覧に無いファイルへの録音は行き先が無い録音にする（正常系）
  test("preview_shell_when_voice_claude_md_listed_while_restoring", async () => {
    // 準備
    enableVoice();
    const target = "claude-md:/outside/CLAUDE.md";
    const recording = persistedRecording({ key: `${target}#`, destination: { target, loc: null }, label: "CLAUDE.md へのコメント" });
    let finishListing = (): void => undefined;
    persist.listPersisted.mockReturnValue(new Promise((resolve) => { finishListing = () => { resolve([{ recording, release: vi.fn() }]); }; }));
    let releaseFiles = (): void => undefined;
    const files = new Promise<undefined>((resolve) => { releaseFiles = () => { resolve(undefined); }; });
    server.use(
      http.get("*/api/claude-md", async () => {
        await files;
        return HttpResponse.json({ files: CLAUDE_MD_FILES });
      }),
    );
    renderRoute("/?tab=claude-md");
    await waitFor(() => { expect(persist.listPersisted).toHaveBeenCalled(); });
    // 実行（一覧を取得した後に、残っている録音の参照が終わる）
    releaseFiles();
    await claudeMdRow("video");
    finishListing();
    // 検証
    expect(await screen.findByRole("button", { name: "文字起こし" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "入力欄を開く" })).toBeNull();
  });

  // CLAUDE.md へ向けたスレッドの向けた先を押すと、そのペインを開く（正常系）
  test.each([
    { target: "local-rule", file: "CLAUDE.local.md", rule: "local" },
    { target: VIDEO_TARGET, file: "CLAUDE.md", rule: "video" },
  ])("preview_shell_when_rule_target ($target)", async ({ target, file, rule }) => {
    // 準備
    const threads = {
      threads: [
        { id: "TH-7", status: "open", summary: "表の列", tags: [], target, target_title: file, loc: null, events: [], keep: null, posts: [{ id: "TH-7-1", author: "ai", body: "表を 3 列にしました", created: "2026-11-01T00:00:00+00:00", seen: true }] },
      ],
    };
    server.use(http.get("/api/threads", () => HttpResponse.json(threads)));
    renderRoute("/?tab=decisions&id=D-1&panel=comments&thread=TH-7");
    await screen.findByText("表を 3 列にしました");
    // 実行
    await waitFor(() => { expect(screen.getByRole("button", { name: new RegExp(`^${file}`) })).toBeEnabled(); });
    await userEvent.click(screen.getByRole("button", { name: new RegExp(`^${file}`) }));
    // 検証
    expect(await screen.findByRole("heading", { name: file, level: 2 })).toBeInTheDocument();
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("rule")).toBe(rule); });
    expect(new URLSearchParams(window.location.search).get("id")).toBeNull();
  });
});

describe("PreviewShell pages", () => {
  const DOCS = Array.from({ length: 101 }, (_, at) => ({ id: `A-${String(at + 1)}`, title: `資料 ${String(at + 1)}`, status: "完成", created: "2026-11-01T00:00:00+00:00", updated: "2026-11-01T00:00:00+00:00" }));

  afterEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  // お気に入りの指定を変えると、全ての画面のページを 1 ページ目に戻す（正常系）
  test.each<{ name: string; path: string; prefs: Partial<Prefs>; page: string | null; kept: boolean }>([
    { name: "first", path: "/?tab=docs&page=3", prefs: { favoritesFirst: false }, page: null, kept: false },
    { name: "only", path: "/?tab=docs&page=3", prefs: { favoritesOnly: true }, page: null, kept: false },
    { name: "overview", path: "/", prefs: { favoritesOnly: true }, page: null, kept: false },
    { name: "none", path: "/?tab=docs&page=2", prefs: {}, page: "2", kept: true },
    { name: "minimap", path: "/?tab=docs&page=2", prefs: { minimap: false }, page: "2", kept: true },
  ])("preview_shell_when_favorite_prefs_changed ($name)", async ({ path, prefs, page, kept }) => {
    // 準備
    stubRecords({ docs: DOCS, favorites: DOCS.slice(0, 51).map(({ id }) => id) });
    writeListPages({ tab: "docs", view: "cards", pages: { page: 2 } });
    writeListPages({ tab: "tasks", view: "board", pages: { pages: { 完了: 2 } } });
    renderRoute(path);
    if (path === "/") await screen.findByRole("heading", { level: 1 });
    else await screen.findByRole("navigation", { name: "資料の一覧のページ" });
    const before = window.history.length;
    // 実行
    act(() => { writePrefs(prefs); });
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("page")).toBe(page); });
    await waitFor(() => { expect(readListPages({ tab: "tasks", view: "board" })).toEqual(kept ? { pages: { 完了: 2 } } : {}); });
    expect(readListPages({ tab: "docs", view: "cards" })).toEqual(kept ? { page: 2 } : {});
    expect(window.history.length).toBe(before);
  });
});

describe("PreviewShell Esc", () => {
  const search = (): URLSearchParams => new URLSearchParams(window.location.search);
  const press = async (): Promise<void> => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    await userEvent.keyboard("{Escape}");
  };

  afterEach(() => {
    window.innerWidth = 1024;
    useEditSessionStore.getState().closeAdd();
    usePanelFrontStore.setState({ front: "left" });
  });

  // Esc で開いているものを 1 つ閉じる（正常系）
  test.each([
    { name: "detail", path: "/?tab=tasks&id=T-1", role: "complementary" as const, label: "詳細" },
    { name: "display", path: "/?tab=tasks&panel=display", role: "dialog" as const, label: "表示の設定" },
  ])("preview_shell_when_escape ($name)", async ({ path, role, label }) => {
    // 準備
    renderRoute(path);
    await screen.findByRole(role, { name: label });
    // 実行
    await press();
    // 検証
    await waitFor(() => { expect(screen.queryByRole(role, { name: label })).not.toBeInTheDocument(); });
    expect(search().get("tab")).toBe("tasks");
  });

  // Esc で項目の追加の入力を閉じる（正常系）
  test("preview_shell_when_escape (add)", async () => {
    // 準備
    renderRoute("/?tab=tasks");
    await screen.findByRole("heading", { level: 1, name: "タスク" });
    act(() => { useEditSessionStore.getState().startAdd("tasks"); });
    await screen.findByRole("complementary", { name: "タスクを追加" });
    // 実行
    await press();
    // 検証
    expect(screen.queryByRole("complementary", { name: "タスクを追加" })).not.toBeInTheDocument();
  });

  // Esc で絞り込みのドロワーを閉じる（正常系）
  test("preview_shell_when_escape (drawer)", async () => {
    // 準備
    renderRoute("/?tab=tasks");
    await userEvent.click(await screen.findByRole("button", { name: "絞り込み" }));
    await screen.findByRole("button", { name: "絞り込みを閉じる" });
    // 実行
    await press();
    // 検証
    expect(screen.queryByRole("button", { name: "絞り込みを閉じる" })).not.toBeInTheDocument();
  });

  // 全画面では元の大きさに戻すのみ（正常系）
  test("preview_shell_when_escape (full)", async () => {
    // 準備
    renderRoute("/?tab=tasks&id=T-1&full=1");
    await screen.findByRole("button", { name: "元の大きさに戻す" });
    // 実行
    await press();
    // 検証
    await waitFor(() => { expect(search().has("full")).toBe(false); });
    expect(await screen.findByRole("complementary", { name: "詳細" })).toBeInTheDocument();
    expect(search().get("id")).toBe("T-1");
  });

  // グレーアウトの下の詳細パネルより先に、左のパネルを閉じる（正常系）
  test("preview_shell_when_escape_both (scrim)", async () => {
    // 準備
    window.innerWidth = 1440;
    renderRoute("/?tab=tasks&id=T-1&panel=display");
    await screen.findByRole("dialog", { name: "表示の設定" });
    await screen.findByRole("complementary", { name: "詳細" });
    // 実行
    await press();
    // 検証
    await waitFor(() => { expect(search().has("panel")).toBe(false); });
    expect(search().get("id")).toBe("T-1");
    // 実行
    await press();
    // 検証
    await waitFor(() => { expect(search().has("id")).toBe(false); });
  });

  // ピン止めしている間は、入力欄・手前の詳細パネル・コメントの一覧の順に受ける（正常系）
  test("preview_shell_when_escape_both (pinned)", async () => {
    // 準備
    window.innerWidth = 1440;
    writePrefs({ commentsPinned: true });
    renderRoute("/?tab=tasks&id=T-1&panel=comments");
    await screen.findByRole("dialog", { name: "コメント" });
    const input = await screen.findByRole("textbox", { name: /T-1 へのコメント/ });
    act(() => { input.focus(); });
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(input).not.toHaveFocus();
    expect(search().get("id")).toBe("T-1");
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await waitFor(() => { expect(search().has("id")).toBe(false); });
    expect(search().get("panel")).toBe("comments");
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await waitFor(() => { expect(search().has("panel")).toBe(false); });
  });

  // CLAUDE.md のペインは Esc で閉じない（正常系）
  test.each([
    { name: "only", panel: "" },
    { name: "display", panel: "&panel=display" },
  ])("preview_shell_when_escape_workspace_rule ($name)", async ({ panel }) => {
    // 準備
    renderRoute(`/?tab=tasks&rule=local${panel}`);
    await screen.findByRole("complementary", { name: PANE });
    if (panel !== "") await screen.findByRole("dialog", { name: "表示の設定" });
    // 実行
    await press();
    // 検証
    await waitFor(() => { expect(search().has("panel")).toBe(false); });
    expect(search().get("rule")).toBe("local");
    expect(screen.getByRole("complementary", { name: PANE })).toBeInTheDocument();
  });
});

describe("PreviewShell focus", () => {
  const TASKS = [
    { id: "T-1", title: "T-1の題", status: "未着手", related: [{ to: "T-2", type: "depends_on" }] },
    { id: "T-2", title: "T-2の題", status: "進行中" },
  ];
  const THREAD = { id: "TH-1", status: "open", summary: "T-1 の相談", tags: [], target: "T-1", target_title: "T-1の題", loc: null, events: [], keep: null, posts: [{ id: "TH-1-1", author: "ai", body: "T-1 の進め方", created: "2026-11-01T00:00:00+00:00", seen: true }] };
  const T1_EDIT = { id: "E-1", target: "T-1", op: "set", key: "reason", value: "理由", before: null, created: "2026-11-01T00:00:00+00:00" };
  const ADD_EDIT = { id: "E-2", target: "new-1", op: "item-add", key: "tasks", value: { title: "足す", status: "未着手", task_type: "作業" }, before: null, created: "2026-11-01T00:00:00+00:00" };
  const TABLE = "/?tab=tasks&view=table";
  const THREAD_OPEN = `${TABLE}&panel=comments&thread=TH-1`;

  beforeEach(() => {
    window.innerWidth = 1440;
    stubRecords({ tasks: TASKS });
    server.use(http.get("*/api/threads", () => HttpResponse.json({ threads: [THREAD] })));
  });

  afterEach(() => {
    window.innerWidth = 1024;
    writePrefs({ commentsPinned: null });
    useEditSessionStore.getState().closeAdd();
    useRightEntryStore.setState({ entry: { within: false } });
    usePanelFrontStore.setState({ front: "left" });
  });

  const search = (): URLSearchParams => new URLSearchParams(window.location.search);
  const press = async (name: string | RegExp): Promise<void> => { await userEvent.click(await screen.findByRole("button", { name })); };
  const row = (id: string): HTMLElement | null => document.querySelector<HTMLElement>(`tr[data-id="${id}"] button[data-id="${id}"]`);
  const card = (id: string): HTMLElement | null => document.querySelector<HTMLElement>(`mdmark-view [data-key="${id}"]`);
  const pressRow = async (id: string): Promise<void> => {
    await waitFor(() => { expect(row(id)).not.toBeNull(); });
    await userEvent.click(row(id) as HTMLElement);
    await waitFor(() => { expect(search().get("id")).toBe(id); });
  };
  /** スレッドの向けた項目のリンク */
  const target = (): HTMLElement => within(screen.getByRole("dialog", { name: "コメント" })).getByRole("button", { name: /T-1の題/ });
  /** スレッドの書き込みの本文の「T-1」のボタン */
  const bodyId = (): HTMLElement | null => screen.getByRole("dialog", { name: "コメント" }).querySelector<HTMLElement>('[data-part="body"] button');
  const pressBodyId = async (): Promise<void> => {
    await waitFor(() => { expect(bodyId()).toHaveTextContent("T-1"); });
    await userEvent.click(bodyId() as HTMLElement);
    await waitFor(() => { expect(search().get("id")).toBe("T-1"); });
  };
  const pressTarget = async (): Promise<void> => {
    await waitFor(() => { expect(target()).toBeInTheDocument(); });
    await userEvent.click(target());
    await waitFor(() => { expect(search().get("id")).toBe("T-1"); });
  };
  /** 詳細の中のリンクで T-2 へ移る */
  const pressLink = async (): Promise<void> => {
    const detail = await screen.findByRole("complementary", { name: "詳細" });
    await waitFor(() => { expect(detail.querySelector('button[data-id="T-2"]')).not.toBeNull(); });
    await userEvent.click(detail.querySelector<HTMLElement>('button[data-id="T-2"]') as HTMLElement);
    await waitFor(() => { expect(search().get("id")).toBe("T-2"); });
  };
  const pressSearch = async (): Promise<void> => {
    await press("すべての項目を検索");
    await userEvent.keyboard("T-2の題");
    await userEvent.click(await screen.findByRole("option", { name: /T-2の題/ }));
    await waitFor(() => { expect(search().get("id")).toBe("T-2"); });
  };

  // 詳細パネルを閉じた後に、開いた場所へフォーカスを移す（正常系）
  test.each<{ name: string; path: string; pinned?: boolean; steps: (() => Promise<void>)[]; focused: () => HTMLElement | null }>([
    { name: "row", path: TABLE, steps: [() => pressRow("T-1")], focused: () => row("T-1") },
    { name: "row_link", path: TABLE, steps: [() => pressRow("T-1"), pressLink], focused: () => row("T-2") },
    { name: "row_full", path: TABLE, steps: [() => pressRow("T-1"), () => press("全画面表示"), () => press("元の大きさに戻す")], focused: () => row("T-1") },
    { name: "thread", path: THREAD_OPEN, steps: [pressTarget], focused: target },
    { name: "thread_body", path: THREAD_OPEN, steps: [pressBodyId], focused: bodyId },
    { name: "thread_link", path: THREAD_OPEN, steps: [pressTarget, pressLink], focused: target },
    { name: "thread_closed", path: THREAD_OPEN, steps: [pressTarget, () => press("コメントの一覧を閉じる")], focused: () => row("T-1") },
    {
      name: "filtered",
      path: TABLE,
      steps: [
        () => pressRow("T-1"),
        () => press("絞り込み"),
        async () => { await userEvent.click(await screen.findByRole("checkbox", { name: /進行中/ })); },
        () => press("絞り込みを閉じる"),
        async () => { await waitFor(() => { expect(row("T-1")).toBeNull(); }); },
      ],
      focused: () => screen.getByRole("main"),
    },
    { name: "pinned_row", path: THREAD_OPEN, pinned: true, steps: [pressTarget, () => pressRow("T-2")], focused: () => row("T-2") },
    {
      name: "searched",
      path: THREAD_OPEN,
      steps: [
        pressTarget,
        pressSearch,
        // 全体の検索で開いた詳細パネルも、コメントの一覧とグレーアウトより前に残す
        async () => { expect(await screen.findByRole("complementary", { name: "詳細" })).toHaveAttribute("data-raised"); },
        async () => { await waitFor(() => { expect(card("T-2")).not.toBeNull(); }); },
      ],
      focused: () => card("T-2"),
    },
  ])("preview_shell_when_detail_closed_focus ($name)", async ({ path, pinned, steps, focused }) => {
    // 準備
    if (pinned === true) writePrefs({ commentsPinned: true });
    renderRoute(path);
    for (const step of steps) await step();
    // 実行
    await press("詳細を閉じる");
    // 検証
    await waitFor(() => {
      expect(screen.queryByRole("complementary", { name: "詳細" })).toBeNull();
      expect(focused()).toHaveFocus();
    });
  });

  // 項目の追加の入力を閉じた後に、開いた場所へフォーカスを移す（正常系）
  test.each<{ name: string; path: string; pinned?: boolean; open: () => Promise<void>; dropped?: boolean; focused: () => HTMLElement }>([
    { name: "add_button", path: TABLE, open: () => press("タスクの項目を追加"), focused: () => screen.getByRole("button", { name: "タスクの項目を追加" }) },
    {
      name: "add_button_after_thread",
      path: THREAD_OPEN,
      pinned: true,
      open: async () => {
        await pressTarget();
        await press("タスクの項目を追加");
      },
      focused: () => screen.getByRole("button", { name: "タスクの項目を追加" }),
    },
    { name: "pending", path: `${TABLE}&panel=pending`, open: () => press("タスクを追加「足す」を開く"), focused: () => screen.getByRole("button", { name: "タスクを追加「足す」を開く" }) },
    { name: "pending_dropped", path: `${TABLE}&panel=pending`, open: () => press("タスクを追加「足す」を開く"), dropped: true, focused: () => screen.getByRole("heading", { name: "保存待ち" }) },
  ])("preview_shell_when_add_closed_focus ($name)", async ({ path, pinned, open, dropped, focused }) => {
    // 準備
    if (pinned === true) writePrefs({ commentsPinned: true });
    stubEdits([ADD_EDIT]);
    const { queryClient } = renderRoute(path);
    await open();
    await screen.findByRole("complementary", { name: "タスクを追加" });
    if (dropped === true) {
      stubEdits([]);
      await act(() => queryClient.invalidateQueries());
      await waitFor(() => { expect(screen.queryByRole("button", { name: "タスクを追加「足す」を開く" })).toBeNull(); });
    }
    // 実行
    await press("追加の入力を閉じる");
    // 検証
    await waitFor(() => {
      expect(screen.queryByRole("complementary", { name: "タスクを追加" })).toBeNull();
      expect(focused()).toHaveFocus();
    });
  });

  // 保存待ちのパネルから開いた詳細パネルと項目の追加の入力を、左のパネルより前に出す（正常系）
  test.each([
    { name: "item", headings: ["T-1「T-1の題」を開く"], panel: "詳細" },
    { name: "added", headings: ["タスクを追加「足す」を開く"], panel: "タスクを追加" },
    { name: "added_then_item", headings: ["タスクを追加「足す」を開く", "T-1「T-1の題」を開く"], panel: "詳細" },
    { name: "item_then_added", headings: ["T-1「T-1の題」を開く", "タスクを追加「足す」を開く"], panel: "タスクを追加" },
  ])("preview_shell_when_opened_from_pending ($name)", async ({ headings, panel }) => {
    // 準備
    stubEdits([T1_EDIT, ADD_EDIT]);
    renderRoute(`${TABLE}&panel=pending`);
    // 実行
    for (const heading of headings) await press(heading);
    // 検証
    expect(await screen.findByRole("complementary", { name: panel })).toHaveAttribute("data-raised");
    expect(search().get("panel")).toBe("pending");
  });

  // 記録に無い項目の URL を開いても、フォーカスを移さない（正常系）
  test("preview_shell_when_unknown_item", async () => {
    // 実行
    renderRoute(`${TABLE}&id=T-99`);
    await waitFor(() => { expect(search().has("id")).toBe(false); });
    await act(async () => { await new Promise((resolve) => { window.setTimeout(resolve, 50); }); });
    // 検証
    expect(document.body).toHaveFocus();
  });

  const RULE_THREAD = { ...THREAD, id: "TH-7", summary: "表の列", target: "local-rule", target_title: "CLAUDE.local.md", posts: [{ id: "TH-7-1", author: "ai", body: "表を 3 列にしました", created: "2026-11-01T00:00:00+00:00", seen: true }] };
  const RULE_OPEN = `${TABLE}&panel=comments&thread=TH-7`;
  const stubRuleThread = (): void => {
    server.use(http.get("*/api/threads", () => HttpResponse.json({ threads: [THREAD, RULE_THREAD] })));
  };
  const rulePane = (): HTMLElement => screen.getByRole("complementary", { name: PANE });
  const ruleTarget = (): HTMLElement => within(screen.getByRole("dialog", { name: "コメント" })).getByRole("button", { name: /^CLAUDE\.local\.md/ });
  const pressRuleTarget = async (): Promise<void> => {
    await waitFor(() => { expect(ruleTarget()).toBeInTheDocument(); });
    await userEvent.click(ruleTarget());
    await screen.findByRole("complementary", { name: PANE });
  };
  /** 「CLAUDE.md」タブの一覧の CLAUDE.local.md の行 */
  const LOCAL_ROW = '[data-claude-md="local"]';
  const localRow = (): HTMLElement => document.querySelector<HTMLElement>(LOCAL_ROW) ?? document.body;
  const claudeMdTab = (): HTMLElement => document.querySelector<HTMLElement>('[data-tab="claude-md"]') ?? document.body;
  const CLAUDE_MD_TAB = "/?tab=claude-md";

  // コメントの一覧から開いた CLAUDE.md のペインのみを前に出す（正常系）
  test.each<{ name: string; steps: (() => Promise<void>)[]; raised: boolean }>([
    { name: "thread", steps: [], raised: true },
    {
      name: "item_and_back",
      steps: [
        () => press("一覧へ戻る"),
        async () => {
          await waitFor(() => { expect(document.querySelector('[data-focus="thread:TH-1"]')).not.toBeNull(); });
          await userEvent.click(document.querySelector<HTMLElement>('[data-focus="thread:TH-1"]') as HTMLElement);
        },
        pressTarget,
        async () => { await userEvent.click(within(await screen.findByRole("complementary", { name: "詳細" })).getByRole("button", { name: "前の項目へ戻る" })); },
      ],
      raised: true,
    },
    { name: "reopened", steps: [() => press("CLAUDE.local.md を閉じる"), () => openClaudeMd("local")], raised: false },
  ])("preview_shell_when_rule_from_comments ($name)", async ({ steps, raised }) => {
    // 準備
    stubRuleThread();
    renderRoute(RULE_OPEN);
    // 実行
    await pressRuleTarget();
    for (const step of steps) await step();
    // 検証
    const pane = await screen.findByRole("complementary", { name: PANE });
    await waitFor(() => { expect(pane.hasAttribute("data-raised")).toBe(raised); });
    expect(screen.getByRole("dialog", { name: "コメント" }).getAttribute("aria-modal")).toBe(raised ? "false" : "true");
  });

  // CLAUDE.md のペインを閉じた後に、開いた場所へフォーカスを移す（正常系）
  test.each<{ name: string; path: string; steps: (() => Promise<void>)[]; close?: () => Promise<void>; focused: () => HTMLElement }>([
    { name: "row", path: CLAUDE_MD_TAB, steps: [() => openClaudeMd("local")], focused: localRow },
    {
      name: "other_tab",
      path: CLAUDE_MD_TAB,
      steps: [() => openClaudeMd("local"), async () => { await userEvent.click(within(screen.getByRole("navigation", { name: "項目の種類" })).getByRole("link", { name: /^タスク/ })); }],
      focused: claudeMdTab,
    },
    {
      name: "navigated",
      path: CLAUDE_MD_TAB,
      steps: [() => openClaudeMd("local"), async () => { await waitFor(() => { expect(rulePane()).toContainElement(document.activeElement as HTMLElement); }); }],
      close: () => {
        act(() => { window.history.back(); });
        return Promise.resolve();
      },
      focused: localRow,
    },
    { name: "thread", path: RULE_OPEN, steps: [pressRuleTarget], focused: ruleTarget },
    {
      name: "thread_removed",
      path: RULE_OPEN,
      steps: [
        pressRuleTarget,
        async () => {
          server.use(http.get("*/api/threads", () => HttpResponse.json({ threads: [THREAD] })));
          act(() => FakeEventSource.last?.emit({ type: "changed" }));
          await waitFor(() => { expect(within(screen.getByRole("dialog", { name: "コメント" })).queryByRole("button", { name: /^CLAUDE\.local\.md/ })).toBeNull(); });
        },
      ],
      focused: () => within(screen.getByRole("dialog", { name: "コメント" })).getByRole("heading", { name: "コメント" }),
    },
    { name: "thread_closed", path: RULE_OPEN, steps: [pressRuleTarget, () => press("コメントの一覧を閉じる")], focused: claudeMdTab },
  ])("preview_shell_when_rule_closed_focus ($name)", async ({ path, steps, close, focused }) => {
    // 準備
    stubRuleThread();
    const { queryClient } = renderRoute(path);
    const disconnect = connectEvents(queryClient);
    for (const step of steps) await step();
    // 実行
    await (close === undefined ? press("CLAUDE.local.md を閉じる") : close());
    // 検証
    await waitFor(() => {
      expect(screen.queryByRole("complementary", { name: PANE })).toBeNull();
      expect(focused()).toHaveFocus();
    });
    disconnect();
  });

  // 適用していない入力の破棄を取り消した場合は、フォーカスをペインの中に残す（正常系）
  test("preview_shell_when_rule_closed_focus (canceled)", async () => {
    // 準備
    stubRuleThread();
    renderRoute(CLAUDE_MD_TAB);
    await openClaudeMd("local");
    await userEvent.click(within(await screen.findByRole("complementary", { name: PANE })).getByRole("button", { name: "編集する" }));
    await userEvent.type(await screen.findByRole("textbox", { name: "CLAUDE.local.md の本文" }), "|");
    // 実行
    await press("CLAUDE.local.md を閉じる");
    await userEvent.click(within(await screen.findByRole("dialog", { name: "適用していない入力を破棄しますか" })).getByRole("button", { name: "キャンセル" }));
    // 検証
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "適用していない入力を破棄しますか" })).toBeNull();
      expect(rulePane()).toContainElement(document.activeElement as HTMLElement);
    });
  });
});

describe("PreviewShell layers", () => {
  const THREAD = { id: "TH-1", status: "open", summary: "T-1 の相談", tags: [], target: "T-1", target_title: "T-1の題", loc: null, events: [], keep: null, posts: [{ id: "TH-1-1", author: "ai", body: "質問", created: "2026-11-01T00:00:00+00:00", seen: true }] };
  const EDIT = { id: "E-1", target: "T-1", op: "set", key: "reason", value: "理由", before: null, created: "2026-11-01T00:00:00+00:00" };

  beforeEach(() => {
    window.innerWidth = 1440;
    stubRecords({ tasks: [{ id: "T-1", title: "T-1の題", status: "未着手" }] });
    stubEdits([EDIT]);
    server.use(http.get("*/api/threads", () => HttpResponse.json({ threads: [THREAD] })));
  });

  afterEach(() => {
    window.innerWidth = 1024;
    writePrefs({ commentsPinned: null });
    useRightEntryStore.setState({ entry: { within: false } });
    usePanelFrontStore.setState({ front: "left" });
  });

  /** 絞り込みのボタン（条件があると、名前の後ろに件数が付く） */
  const FILTER = /^絞り込み(（|$)/;
  const search = (): URLSearchParams => new URLSearchParams(window.location.search);
  const press = async (name: string | RegExp): Promise<void> => { await userEvent.click(await screen.findByRole("button", { name })); };
  const pressThreadTarget = async (): Promise<void> => {
    await userEvent.click(await within(await screen.findByRole("dialog", { name: "コメント" })).findByRole("button", { name: /T-1の題/ }));
    await screen.findByRole("complementary", { name: "詳細" });
  };
  const drawer = (): HTMLElement | null => screen.queryByRole("dialog", { name: "絞り込み" });
  /** `inert` の要素の中にある区画の名前 */
  const inertRegions = (): string[] => {
    const regions = {
      topbar: screen.getByRole("navigation", { name: "項目の種類" }),
      main: screen.getByRole("main"),
      detail: screen.queryByRole("complementary", { name: "詳細" }),
      comments: screen.queryByRole("dialog", { name: "コメント" }),
      display: screen.queryByRole("dialog", { name: "表示の設定" }),
    };
    return Object.entries(regions).filter(([, element]) => (element?.closest("[inert]") ?? null) !== null).map(([name]) => name);
  };

  // 開いているパネルの後ろの区画のみを操作できなくする（正常系）
  test.each<{ name: string; width: number; path: string; open?: () => Promise<void>; expected: string[]; closes: string[] }>([
    { name: "display", width: 1440, path: "/?tab=tasks&id=T-1&panel=display", expected: ["main", "detail"], closes: ["表示の設定を閉じる", "詳細を閉じる"] },
    { name: "raised", width: 1440, path: "/?tab=tasks&panel=comments&thread=TH-1", open: pressThreadTarget, expected: ["main"], closes: ["詳細を閉じる", "コメントの一覧を閉じる"] },
    { name: "narrow_raised", width: 390, path: "/?tab=tasks&panel=comments&thread=TH-1", open: pressThreadTarget, expected: ["topbar", "main", "comments"], closes: ["詳細を閉じる", "コメントの一覧を閉じる"] },
    { name: "narrow_display", width: 390, path: "/?tab=tasks&panel=display", expected: ["topbar", "main"], closes: ["表示の設定を閉じる"] },
    { name: "drawer", width: 1440, path: "/?tab=tasks&id=T-1", open: () => press(FILTER), expected: ["detail"], closes: ["絞り込みを閉じる", "詳細を閉じる"] },
  ])("preview_shell_when_behind_inert ($name)", async ({ width, path, open, expected, closes }) => {
    // 準備
    window.innerWidth = width;
    renderRoute(path);
    await screen.findByRole("heading", { level: 1, name: "タスク" });
    if (path.includes("id=")) await screen.findByRole("complementary", { name: "詳細" });
    // 実行
    await open?.();
    // 検証
    await waitFor(() => { expect(inertRegions()).toEqual(expected); });
    // 実行（開いたパネルを全て閉じる）
    for (const name of closes) await press(name);
    // 検証
    await waitFor(() => { expect(document.querySelector("[inert]")).toBeNull(); });
  });

  // 左のパネルが後ろになる幅では、開いた右のパネルの見出しへフォーカスを移し、閉じると押した要素へ戻す（正常系）
  test.each([
    { name: "comments", width: 390, path: "&panel=comments&thread=TH-1", pressed: /T-1の題/, heading: "T-1の題", close: "詳細を閉じる" },
    { name: "pending", width: 390, path: "&panel=pending", pressed: "T-1「T-1の題」を開く", heading: "T-1の題", close: "詳細を閉じる" },
    { name: "pending_added", width: 390, path: "&panel=pending", pressed: "タスクを追加「足す」を開く", heading: "タスクを追加", close: "追加の入力を閉じる" },
    { name: "wide", width: 1440, path: "&panel=comments&thread=TH-1", pressed: /T-1の題/, heading: null, close: "詳細を閉じる" },
  ])("preview_shell_when_left_inert_focus ($name)", async ({ width, path, pressed, heading, close }) => {
    // 準備
    window.innerWidth = width;
    stubEdits([EDIT, { id: "E-2", target: "new-1", op: "item-add", key: "tasks", value: { title: "足す", status: "未着手", task_type: "作業" }, before: null, created: "2026-11-01T00:00:00+00:00" }]);
    renderRoute(`/?tab=tasks${path}`);
    const left = await waitFor(() => {
      const panel = document.querySelector<HTMLElement>("[data-side-panel]");
      if (panel === null) throw new Error("左のパネルが描かれていない");
      return panel;
    });
    const button = await within(left).findByRole("button", { name: pressed });
    // 実行
    await userEvent.click(button);
    // 検証
    const right = await waitFor(() => {
      const panel = document.querySelector<HTMLElement>("aside[data-raised]");
      if (panel === null) throw new Error("右のパネルが前に出ていない");
      return panel;
    });
    await waitFor(() => { expect(heading === null ? button : within(right).getByRole("heading", { level: 2, name: heading })).toHaveFocus(); });
    // 実行（右のパネルを閉じる）
    await press(close);
    // 検証
    await waitFor(() => { expect(within(left).getByRole("button", { name: pressed })).toHaveFocus(); });
  });

  // 左のパネルを開くとドロワーを閉じ、パネルを閉じても開き直さない（正常系）
  test.each([
    { panel: "comments", button: /^コメント（/, close: "コメントの一覧を閉じる" },
    { panel: "display", button: "表示の設定", close: "表示の設定を閉じる" },
    { panel: "pending", button: /^保存待ち（/, close: "保存待ちの編集を閉じる" },
  ])("preview_shell_when_drawer_exclusive (open_$panel)", async ({ panel, button, close }) => {
    // 準備
    renderRoute("/?tab=tasks");
    await screen.findByRole("button", { name: button });
    await press(FILTER);
    expect(drawer()).toBeInTheDocument();
    // 実行
    await press(button);
    // 検証
    await waitFor(() => {
      expect(search().get("panel")).toBe(panel);
      expect(drawer()).toBeNull();
      expect(document.querySelector("[data-side-panel]")).toContainElement(document.activeElement as HTMLElement);
    });
    // 実行（パネルを閉じる）
    await press(close);
    // 検証
    await waitFor(() => { expect(search().has("panel")).toBe(false); });
    expect(drawer()).toBeNull();
  });

  // 絞り込みのボタンを押すと、左のパネルを閉じてドロワーを開く（正常系）
  test.each<{ name: string; panel: string; pinned: true | null }>([
    { name: "comments", panel: "comments", pinned: null },
    { name: "pinned", panel: "comments", pinned: true },
    { name: "display", panel: "display", pinned: null },
    { name: "pending", panel: "pending", pinned: null },
  ])("preview_shell_when_drawer_exclusive (filter_$name)", async ({ panel, pinned }) => {
    // 準備
    writePrefs({ commentsPinned: pinned });
    renderRoute(`/?tab=tasks&panel=${panel}`);
    await waitFor(() => { expect(document.querySelector("[data-side-panel]")).not.toBeNull(); });
    const entries = window.history.length;
    // 実行
    await press(FILTER);
    // 検証
    await waitFor(() => {
      expect(search().has("panel")).toBe(false);
      expect(drawer()).toContainElement(document.activeElement as HTMLElement);
    });
    expect(window.history.length).toBe(entries);
    expect(readPrefs().commentsPinned ?? null).toBe(pinned);
  });

  // 一覧の無いタブで左のパネルを開くと、一覧へ戻ってもドロワーを開かない（正常系）
  test("preview_shell_when_drawer_exclusive (overview)", async () => {
    // 準備
    renderRoute("/?tab=tasks");
    await press(FILTER);
    const tabs = screen.getByRole("navigation", { name: "項目の種類" });
    await userEvent.click(within(tabs).getByRole("link", { name: /^概要/ }));
    await waitFor(() => { expect(search().get("tab") ?? "overview").toBe("overview"); });
    // 実行
    await press(/^コメント（/);
    await press("コメントの一覧を閉じる");
    await userEvent.click(within(tabs).getByRole("link", { name: /^タスク/ }));
    // 検証
    await screen.findByRole("heading", { level: 1, name: "タスク" });
    expect(drawer()).toBeNull();
  });

  // ブラウザの「戻る」で左のパネルが開いた場合もドロワーを閉じる（正常系）
  test("preview_shell_when_drawer_exclusive (history_back)", async () => {
    // 準備
    renderRoute("/?tab=tasks&panel=comments&thread=TH-1");
    await pressThreadTarget();
    await press("詳細を閉じる");
    await press("コメントの一覧を閉じる");
    await waitFor(() => { expect(search().has("panel")).toBe(false); });
    await press(FILTER);
    expect(drawer()).toBeInTheDocument();
    // 実行
    act(() => { window.history.back(); });
    // 検証
    expect(await screen.findByRole("dialog", { name: "コメント" })).toBeInTheDocument();
    expect(drawer()).toBeNull();
  });
});

describe("PreviewShell records invalid", () => {
  // 記録を参照できない画面へ Tab で移れる（異常系）
  test("preview_shell_when_records_invalid", async () => {
    // 準備
    server.use(
      http.get("/api/records", () =>
        HttpResponse.json(
          { type: "about:blank", title: "Unprocessable Entity", status: 422, detail: "decisions.yaml: items[0].status: 決めた値ではありません\ndecisions.yaml: items[1].status: 決めた値ではありません" },
          { status: 422, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    // 実行
    renderRoute("/");
    // 検証
    const main = await screen.findByRole("main", { name: "記録の読み込みの失敗" });
    expect(main).toHaveAttribute("tabindex", "0");
    expect(main).toHaveTextContent("items[0].status: 決めた値ではありません");
    expect(main).toHaveTextContent("items[1].status: 決めた値ではありません");
  });
});
