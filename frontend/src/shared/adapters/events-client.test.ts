import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, onTestFinished, test, vi } from "vitest";

import { checkVoiceDestination, connectEvents, EVENTS_REOPEN_MS, reconnectEvents } from "@/shared/adapters/events-client";
import { installReloadLog, RELOAD_LOG_KEY, type ReloadLogEntry } from "@/shared/adapters/reload-log";
import { workspaceKey } from "@/shared/core/workspace-path";
import { SESSION_USAGE_QUERY_KEY } from "@/shared/hooks/use-session-info";
import { SESSION_QUERY_KEY } from "@/shared/hooks/use-session-status";
import { useConnectionStore } from "@/shared/stores/connection-store";
import { useDuplicateIdsStore } from "@/shared/stores/duplicate-ids-store";
import { useRefreshHoldStore } from "@/shared/stores/refresh-hold-store";
import { readVoiceState, resetVoiceStore, startVoice, voiceLogContext } from "@/shared/stores/voice-store";
import { FakeEventSource } from "@/testing/fake-event-source";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { fakePersistHandle } from "@/testing/fake-voice-persist";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { stubRecords } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";
import { http, HttpResponse } from "msw";

// 録音を端末に残すモジュール（端末に残せる状態にする）
vi.mock("@/shared/adapters/voice-persist", async (original) => ({
  ...(await original<object>()),
  beginPersist: () => Promise.resolve(fakePersistHandle()),
  listPersisted: () => Promise.resolve([]),
  loadPersistedAudio: () => Promise.resolve(new Blob()),
  removePersisted: () => Promise.resolve(),
}));

// 描いた本文のファイルの再確認の呼び出しを見張る
const { recheckDrawnFiles } = vi.hoisted(() => ({ recheckDrawnFiles: vi.fn() }));
vi.mock("@/shared/core/body-links", async (original) => ({ ...(await original<object>()), recheckDrawnFiles }));

/** T-1 のコメントの入力 */
const T1 = { key: "T-1#", destination: { target: "T-1", loc: null }, view: "panel" as const, label: "T-1 へのコメント", body: "", selection: { start: 0, end: 0 } };

/** 向けた先（省くと T-1）へ録音を始める */
const startRecording = async (target = "T-1"): Promise<void> => {
  installFakeMedia();
  installFakeWakeLock();
  await startVoice({ ...T1, key: `${target}#`, destination: { target, loc: null } });
};

/** 記録の query の再読み込みの回数 */
const recordsInvalidations = (invalidate: { mock: { calls: readonly (readonly unknown[])[] } }): number =>
  invalidate.mock.calls.filter((args) => JSON.stringify((args[0] as { queryKey?: unknown } | undefined)?.queryKey) === JSON.stringify(["/api/records"])).length;

/** セッションの状態の query の再読み込みの回数 */
const sessionInvalidations = (invalidate: { mock: { calls: readonly (readonly unknown[])[] } }): number =>
  invalidate.mock.calls.filter((args) => JSON.stringify((args[0] as { queryKey?: unknown } | undefined)?.queryKey) === JSON.stringify(SESSION_QUERY_KEY)).length;

/** 利用枠の query の再読み込みの回数 */
const usageInvalidations = (invalidate: { mock: { calls: readonly (readonly unknown[])[] } }): number =>
  invalidate.mock.calls.filter((args) => JSON.stringify((args[0] as { queryKey?: unknown } | undefined)?.queryKey) === JSON.stringify(SESSION_USAGE_QUERY_KEY)).length;

afterEach(() => {
  document.body.replaceChildren();
  useRefreshHoldStore.setState({ focused: false, pending: false, heldElement: null, anchor: null });
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
});

describe("connectEvents", () => {
  beforeEach(() => {
    vi.stubGlobal("EventSource", FakeEventSource);
    useConnectionStore.setState({ connection: "online" });
  });

  // changed で再読み込みする（正常系）
  test("connect_events_when_changed", () => {
    // 準備
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const close = connectEvents(queryClient);
    // 実行
    FakeEventSource.last?.emit({ type: "changed" });
    close();
    // 検証
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["/api/records"] });
  });

  // 再読み込みを終えた後に、描いた本文のファイルを再確認する（正常系）
  test("connect_events_when_files_rechecked", async () => {
    // 準備
    recheckDrawnFiles.mockClear();
    const queryClient = new QueryClient();
    const pending: { reply: (() => void) | null } = { reply: null };
    vi.spyOn(queryClient, "invalidateQueries").mockImplementation((filters) =>
      JSON.stringify(filters?.queryKey) === JSON.stringify(["/api/records"]) ? new Promise<void>((resolve) => { pending.reply = resolve; }) : Promise.resolve(),
    );
    onTestFinished(connectEvents(queryClient));
    // 実行
    FakeEventSource.last?.emit({ type: "changed" });
    await new Promise((resolve) => { setTimeout(resolve, 0); });
    const beforeReply = recheckDrawnFiles.mock.calls.length;
    pending.reply?.();
    await vi.waitFor(() => { expect(recheckDrawnFiles).toHaveBeenCalled(); }, WAIT_TIMEOUT_MS);
    // 検証
    expect(beforeReply).toBe(0);
    expect(recheckDrawnFiles).toHaveBeenCalledTimes(1);
  });

  // 接続が戻った場合のみ、利用枠を取得し直す（正常系）
  test.each([
    { type: "open", expected: 1 },
    { type: "session", expected: 0 },
  ] as const)("connect_events_when_usage: $type", ({ type, expected }) => {
    // 準備
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    onTestFinished(connectEvents(queryClient));
    // 実行
    FakeEventSource.last?.emit({ type });
    // 検証
    expect(usageInvalidations(invalidate)).toBe(expected);
  });

  // 切れたら offline（正常系）
  test("connect_events_when_error", () => {
    // 準備
    const close = connectEvents(new QueryClient());
    // 実行
    FakeEventSource.last?.emit({ type: "error" });
    const afterError = useConnectionStore.getState().connection;
    FakeEventSource.last?.emit({ type: "open" });
    close();
    // 検証
    expect(afterError).toBe("offline");
    expect(useConnectionStore.getState().connection).toBe("online");
  });

  // 閉じた接続は画面をもう一度表示したときに作り直す（正常系）
  test("connect_events_when_visible_after_closed", () => {
    // 準備
    const close = connectEvents(new QueryClient());
    const first = FakeEventSource.last;
    if (first === undefined) throw new Error("EventSource が作られていない");
    first.readyState = FakeEventSource.CLOSED;
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    // 実行
    document.dispatchEvent(new Event("visibilitychange"));
    const second = FakeEventSource.last;
    document.dispatchEvent(new Event("visibilitychange"));
    const third = FakeEventSource.last;
    close();
    // 検証
    expect(first.closed).toBe(true);
    expect(second).not.toBe(first);
    expect(third).toBe(second);
  });

  // 閉じた接続は間隔を空けて作り直す（正常系）
  test("connect_events_when_closed", () => {
    // 準備
    vi.useFakeTimers();
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const close = connectEvents(queryClient);
    const first = FakeEventSource.last;
    if (first === undefined) throw new Error("EventSource が作られていない");
    // 実行: 閉じて error
    first.readyState = FakeEventSource.CLOSED;
    first.emit({ type: "error" });
    vi.advanceTimersByTime(EVENTS_REOPEN_MS - 1);
    const beforeReopen = FakeEventSource.last;
    vi.advanceTimersByTime(1);
    const second = FakeEventSource.last;
    // 実行: 作り直した接続も閉じて error
    if (second === undefined) throw new Error("EventSource が作り直されていない");
    second.readyState = FakeEventSource.CLOSED;
    second.emit({ type: "error" });
    vi.advanceTimersByTime(EVENTS_REOPEN_MS);
    const third = FakeEventSource.last;
    if (third === undefined) throw new Error("EventSource が作り直されていない");
    invalidate.mockClear();
    third.emit({ type: "open" });
    const afterOpen = { connection: useConnectionStore.getState().connection, invalidations: recordsInvalidations(invalidate) };
    // 実行: 再接続中（CONNECTING）の error
    third.readyState = FakeEventSource.CONNECTING;
    third.emit({ type: "error" });
    vi.advanceTimersByTime(EVENTS_REOPEN_MS);
    const afterConnecting = FakeEventSource.last;
    close();
    vi.useRealTimers();
    // 検証
    expect(beforeReopen).toBe(first);
    expect(first.closed).toBe(true);
    expect(second).not.toBe(first);
    expect(second.closed).toBe(true);
    expect(third).not.toBe(second);
    expect(afterOpen).toEqual({ connection: "online", invalidations: 1 });
    expect(afterConnecting).toBe(third);
  });

  // duplicate_ids で重なった ID のストアを書き換える（正常系）
  test("connect_events_when_duplicate_ids", () => {
    // 準備
    const close = connectEvents(new QueryClient());
    // 実行
    FakeEventSource.last?.emit({ type: "duplicate_ids", data: JSON.stringify(["D-1"]) });
    close();
    // 検証
    expect(useDuplicateIdsStore.getState().ids).toEqual(["D-1"]);
  });
  // 入力中の changed は保留し、離れたら 1 回だけ再読み込みする（正常系）
  test("connect_events_when_typing", () => {
    // 準備
    const textarea = document.createElement("textarea");
    const button = document.createElement("button");
    document.body.append(textarea, button);
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const close = connectEvents(queryClient);
    textarea.focus();
    // 実行
    FakeEventSource.last?.emit({ type: "changed" });
    FakeEventSource.last?.emit({ type: "changed" });
    const whileTyping = { count: recordsInvalidations(invalidate), pending: useRefreshHoldStore.getState().pending };
    button.focus();
    close();
    // 検証
    expect(whileTyping).toEqual({ count: 0, pending: true });
    expect(recordsInvalidations(invalidate)).toBe(1);
    expect(useRefreshHoldStore.getState().pending).toBe(false);
  });

  // 入力中の open でも、セッションの状態は保留せずに再読み込みする（正常系）
  test("connect_events_when_opened_while_typing", () => {
    // 準備
    const textarea = document.createElement("textarea");
    document.body.append(textarea);
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const close = connectEvents(queryClient);
    textarea.focus();
    // 実行
    FakeEventSource.last?.emit({ type: "error" });
    FakeEventSource.last?.emit({ type: "open" });
    const onOpen = { session: sessionInvalidations(invalidate), records: recordsInvalidations(invalidate), pending: useRefreshHoldStore.getState().pending };
    close();
    // 検証
    expect(onOpen).toEqual({ session: 1, records: 0, pending: true });
  });

  // 音声入力中の changed で行き先が無ければ録音を捨てる（正常系）
  test("connect_events_when_voice_target_removed", async () => {
    // 準備
    await startRecording();
    stubRecords({ tasks: [] });
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const close = connectEvents(queryClient);
    // 実行
    FakeEventSource.last?.emit({ type: "changed" });
    const onChanged = recordsInvalidations(invalidate);
    // 検証
    await vi.waitFor(() => { expect(readVoiceState().notice?.kind).toBe("discarded"); }, WAIT_TIMEOUT_MS);
    close();
    expect(onChanged).toBe(0);
    expect(readVoiceState().session).toBeNull();
    expect(recordsInvalidations(invalidate)).toBe(1);
  });

  // 音声入力の間だけ接続の出来事を読み込み直しの記録に残す（正常系）
  test("connect_events_reload_log", async () => {
    // 準備
    server.use(http.post("/api/reload-log", () => HttpResponse.json({}, { status: 500 })));
    await startRecording();
    const uninstall = installReloadLog(voiceLogContext);
    vi.useFakeTimers();
    const close = connectEvents(new QueryClient());
    const first = FakeEventSource.last;
    if (first === undefined) throw new Error("EventSource が作られていない");
    // 実行: 録音中に閉じて error・作り直して open
    first.readyState = FakeEventSource.CLOSED;
    first.emit({ type: "error" });
    vi.advanceTimersByTime(EVENTS_REOPEN_MS);
    const second = FakeEventSource.last;
    if (second === undefined) throw new Error("EventSource が作り直されていない");
    second.emit({ type: "open" });
    // 実行: 音声入力の無い状態の error
    resetVoiceStore();
    second.readyState = FakeEventSource.CONNECTING;
    second.emit({ type: "error" });
    close();
    uninstall();
    vi.useRealTimers();
    // 検証
    const buffered = JSON.parse(localStorage.getItem(workspaceKey({ key: RELOAD_LOG_KEY })) ?? "[]") as ReloadLogEntry[];
    expect(buffered.map((entry) => entry.event)).toEqual(["page_open", "events_error", "events_reopen", "events_open"]);
    expect(buffered[1]?.detail).toMatchObject({ ready_state: 2 });
    expect(buffered[2]?.detail).toEqual({ reason: "timer" });
  });
});

describe("checkVoiceDestination", () => {
  // 行き先があれば何もしない（正常系）
  test.each(["T-1", "local-rule", "workspace-rule"])("check_voice_destination (%s)", async (target) => {
    // 準備
    await startRecording(target);
    // 実行
    await checkVoiceDestination();
    // 検証
    expect(readVoiceState().session?.key).toBe(`${target}#`);
    expect(readVoiceState().notice).toBeNull();
  });

  // 読み込めなければ何もしない（正常系）
  test("check_voice_destination_when_unreadable", async () => {
    // 準備
    await startRecording();
    server.use(http.get("/api/records", () => HttpResponse.json({ type: "about:blank", title: "Error", status: 422, detail: "x" }, { status: 422 })));
    // 実行
    await checkVoiceDestination();
    // 検証
    expect(readVoiceState().session?.key).toBe("T-1#");
    expect(readVoiceState().notice).toBeNull();
  });
});

describe("reconnectEvents", () => {
  beforeEach(() => {
    vi.stubGlobal("EventSource", FakeEventSource);
    useConnectionStore.setState({ connection: "online", refreshing: false });
  });

  // 接続中でも作り直して再読み込みする（正常系）
  test("reconnect_events", () => {
    // 準備
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const close = connectEvents(queryClient);
    const first = FakeEventSource.last;
    first?.emit({ type: "open" });
    invalidate.mockClear();
    // 実行
    reconnectEvents();
    const refreshingAfterCall = useConnectionStore.getState().refreshing;
    const second = FakeEventSource.last;
    second?.emit({ type: "open" });
    close();
    // 検証
    expect(first?.closed).toBe(true);
    expect(second).not.toBe(first);
    expect(refreshingAfterCall).toBe(true);
    expect(useConnectionStore.getState().refreshing).toBe(false);
    expect(recordsInvalidations(invalidate)).toBe(1);
  });

  // つないでいなければ何もしない（正常系）
  test("reconnect_events_when_not_connected", () => {
    // 準備
    const close = connectEvents(new QueryClient());
    close();
    const before = FakeEventSource.last;
    // 実行
    reconnectEvents();
    // 検証
    expect(FakeEventSource.last).toBe(before);
    expect(useConnectionStore.getState().refreshing).toBe(false);
  });
});
