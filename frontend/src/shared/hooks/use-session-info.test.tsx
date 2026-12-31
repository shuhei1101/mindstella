import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, onTestFinished, test, vi } from "vitest";

import type { SessionStatusReply, SessionUsageReply } from "@/shared/api/generated/model";
import { EMBEDDED_DATA_ID, resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { accountNameOf, SESSION_USAGE_QUERY_KEY, toSessionInfo, useSessionInfo } from "@/shared/hooks/use-session-info";
import { SESSION_QUERY_KEY } from "@/shared/hooks/use-session-status";
import { SESSION_REPLY } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

/** 全ての値を持つ、作業中の応答 */
const WORKING: SessionStatusReply = {
  ...SESSION_REPLY,
  activity: "working",
  account: "/home/u/.claude-sub1",
  balancer_account: "account-a",
  context: { used_tokens: 424_999, max_tokens: 1_000_000, used_percentage: 42 },
  model: { name: "claude-opus-5-6", effort: "high" },
  current_work: { started_at: "2026-12-31T05:22:00+00:00" },
  tmux: { session: "ws-1", attach_command: "tmux attach-session -t '=ws-1'" },
};

const USAGE: SessionUsageReply = { five_hour: { used_percentage: 24.5, resets_at: "2026-12-31T20:00:00Z" }, seven_day: { used_percentage: 27.4, resets_at: null } };

/** 値が 1 つも無い情報 */
const NOTHING = { context: null, usage: { fiveHour: null, weekly: null }, model: null, effort: null, account: null, work: null, tmux: null };

/** 利用枠の要求を数え、呼ばれるたびに、割合が 1 ずつ増える応答を返却する */
const countUsage = (): { count: number } => {
  const state = { count: 0 };
  server.use(
    http.get("*/api/session/usage", () => {
      state.count += 1;
      return HttpResponse.json({ five_hour: { used_percentage: state.count, resets_at: null }, seven_day: null });
    }),
  );
  return state;
};

/** セッションの状態の応答を差し替える */
const replySession = (reply: SessionStatusReply): void => {
  server.use(http.get("*/api/session", () => HttpResponse.json(reply)));
};

/** 5 時間の利用枠を表示している状態の、情報の利用枠 */
const fiveHour = (percent: number) => ({ fiveHour: { percent, resetsAt: null }, weekly: null });

/** hook を呼び、アイコンの状態が決まるまで待つ */
const renderInfo = async (offline = false) => {
  const connection = { offline };
  const view = await renderPreviewHook({ path: "/", useHook: () => ({ session: useSessionInfo(connection) }) });
  await waitFor(() => { expect(view.result.current.session).toBeDefined(); });
  return view;
};

afterEach(() => {
  vi.useRealTimers();
});

describe("toSessionInfo", () => {
  // 応答と利用枠を、画面の値にする（正常系）
  test("to_session_info", () => {
    // 実行
    const result = toSessionInfo({ response: WORKING, usage: USAGE, unavailable: false });
    // 検証
    expect(result).toEqual({
      activity: "working",
      info: {
        context: { percent: 42, used: 424_999, limit: 1_000_000 },
        usage: { fiveHour: { percent: 25, resetsAt: "2026-12-31T20:00:00Z" }, weekly: { percent: 27, resetsAt: null } },
        model: "claude-opus-5-6",
        effort: "high",
        account: "account-a",
        work: { startedAt: "2026-12-31T05:22:00+00:00" },
        tmux: { name: "ws-1", command: "tmux attach-session -t '=ws-1'" },
      },
    });
  });

  // 無い値は null にし、取得中は区別する（正常系）
  test.each([
    { name: "loading", usage: "loading" as const, expected: "loading" },
    { name: "failed", usage: null, expected: { fiveHour: null, weekly: null } },
  ])("to_session_info_when_no_values: $name", ({ usage, expected }) => {
    // 実行
    const result = toSessionInfo({ response: SESSION_REPLY, usage, unavailable: false });
    // 検証
    expect(result).toEqual({ activity: "idle", info: { ...NOTHING, usage: expected } });
  });

  // 状態を取得できない間は、直前の値を使用しない（異常系）
  test.each([
    { name: "never_received", response: null, unavailable: true },
    { name: "disconnected", response: WORKING, unavailable: true },
    { name: "no_response", response: null, unavailable: false },
  ])("to_session_info_when_unavailable: $name", ({ response, unavailable }) => {
    // 実行・検証
    expect(toSessionInfo({ response, usage: USAGE, unavailable })).toEqual({ activity: "unknown", info: NOTHING });
  });
});

describe("accountNameOf", () => {
  // 名前が無ければ、設定のフォルダの名前にする（正常系）
  test.each([
    { name: "balancer", response: { account: "/home/u/.claude-sub1", balancer_account: "account-a" }, expected: "account-a" },
    { name: "folder", response: { account: "/home/u/.claude-sub1", balancer_account: null }, expected: ".claude-sub1" },
    { name: "trailing_slash", response: { account: "/home/u/.claude-sub1/", balancer_account: null }, expected: ".claude-sub1" },
    { name: "none", response: { account: null, balancer_account: null }, expected: null },
  ])("account_name_of: $name", ({ response, expected }) => {
    // 実行・検証
    expect(accountNameOf(response)).toBe(expected);
  });
});

describe("useSessionInfo", () => {
  // 開くまでは利用枠を取得せず、開くと状態と利用枠を取得する（正常系）
  test("use_session_info", async () => {
    // 準備
    replySession(WORKING);
    const usage = countUsage();
    const { result } = await renderInfo();
    expect(result.current.session?.activity).toBe("working");
    expect(usage.count).toBe(0);
    replySession({ ...WORKING, activity: "idle" });
    // 実行
    act(() => { result.current.session?.onOpenChange(true); });
    // 検証
    expect(result.current.session?.info.usage).toBe("loading");
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual(fiveHour(1)); });
    await waitFor(() => { expect(result.current.session?.activity).toBe("idle"); });
  });

  // 開き直すと、前回の利用枠を出したまま取得し直す（正常系）
  test("use_session_info_when_reopened", async () => {
    // 準備
    replySession(WORKING);
    countUsage();
    const { result } = await renderInfo();
    act(() => { result.current.session?.onOpenChange(true); });
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual(fiveHour(1)); });
    act(() => { result.current.session?.onOpenChange(false); });
    // 実行
    act(() => { result.current.session?.onOpenChange(true); });
    // 検証
    expect(result.current.session?.info.usage).toEqual(fiveHour(1));
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual(fiveHour(2)); });
  });

  // 開いている間にアカウントか、動作中のセッションの有無が変わると、取得中にして取得し直す（正常系）
  test.each<{ name: string; changes: Partial<SessionStatusReply> }>([
    { name: "account", changes: { balancer_account: "account-b" } },
    { name: "session", changes: { status: "stopped", activity: "stopped" } },
  ])("use_session_info_when_target_changed: $name", async ({ changes }) => {
    // 準備
    replySession(WORKING);
    countUsage();
    const { result, queryClient } = await renderInfo();
    act(() => { result.current.session?.onOpenChange(true); });
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual(fiveHour(1)); });
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    server.use(http.get("*/api/session/usage", async () => {
      await gate;
      return HttpResponse.json({ five_hour: { used_percentage: 80, resets_at: null }, seven_day: null });
    }));
    replySession({ ...WORKING, ...changes });
    // 実行
    await act(() => queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY }));
    // 検証
    await waitFor(() => { expect(result.current.session?.info.usage).toBe("loading"); });
    release();
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual(fiveHour(80)); });
  });

  // 状態のみの再取得では利用枠を取得し直さず、接続が戻った場合の無効化では取得し直す（正常系）
  test("use_session_info_when_invalidated", async () => {
    // 準備
    replySession(WORKING);
    const usage = countUsage();
    const { result, queryClient } = await renderInfo();
    act(() => { result.current.session?.onOpenChange(true); });
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual(fiveHour(1)); });
    // 実行
    await act(() => queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY }));
    const afterSession = usage.count;
    await act(() => queryClient.invalidateQueries({ queryKey: SESSION_USAGE_QUERY_KEY }));
    // 検証
    expect(afterSession).toBe(1);
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual(fiveHour(2)); });
  });

  // 利用枠を取得できなくても、ほかの値を出す（異常系）
  test("use_session_info_when_usage_failed", async () => {
    // 準備
    replySession(WORKING);
    server.use(http.get("*/api/session/usage", () => HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "接続できません", stage: "balancer" }, { status: 502, headers: { "Content-Type": "application/problem+json" } })));
    const { result } = await renderInfo();
    // 実行
    act(() => { result.current.session?.onOpenChange(true); });
    // 検証
    await waitFor(() => { expect(result.current.session?.info.usage).toEqual({ fiveHour: null, weekly: null }); });
    expect(result.current.session?.info.model).toBe("claude-opus-5-6");
  });

  // 最初の取得の失敗と、接続が切れている間は、状態を取得できない表示にする（異常系）
  test.each([
    { name: "failed", offline: false, reply: () => new HttpResponse(null, { status: 500 }) },
    { name: "offline", offline: true, reply: () => HttpResponse.json(WORKING) },
  ])("use_session_info_when_unavailable: $name", async ({ offline, reply }) => {
    // 準備
    server.use(http.get("*/api/session", reply));
    // 実行
    const { result } = await renderInfo(offline);
    // 検証
    expect(result.current.session?.activity).toBe("unknown");
    expect(result.current.session?.info.model).toBeNull();
  });

  // 一度も取得できていない間に開いても、取得し直す間、状態を取得できない表示を続ける（異常系）
  test("use_session_info_when_opened_after_failure", async () => {
    // 準備
    server.use(http.get("*/api/session", () => new HttpResponse(null, { status: 500 })));
    const { result } = await renderInfo();
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    let refetched = false;
    server.use(http.get("*/api/session", async () => {
      refetched = true;
      await gate;
      return HttpResponse.json(WORKING);
    }));
    // 実行
    act(() => { result.current.session?.onOpenChange(true); });
    await waitFor(() => { expect(refetched).toBe(true); });
    const waiting = result.current.session?.activity;
    release();
    // 検証
    expect(waiting).toBe("unknown");
    await waitFor(() => { expect(result.current.session?.activity).toBe("working"); });
  });

  // 取得に成功した後の失敗でも、直前の値を残さない（異常系）
  test("use_session_info_when_refetch_failed", async () => {
    // 準備
    replySession(WORKING);
    const { result, queryClient } = await renderInfo();
    server.use(http.get("*/api/session", () => new HttpResponse(null, { status: 500 })));
    // 実行
    await act(() => queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY }));
    // 検証
    await waitFor(() => { expect(result.current.session?.activity).toBe("unknown"); });
  });

  // 最初の応答を待つ間と、配る書き出しでは、値を返却しない（正常系）
  test("use_session_info_when_waiting", async () => {
    // 準備
    server.use(http.get("*/api/session", () => new Promise<never>(() => undefined)));
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ session: useSessionInfo({ offline: false }) }) });
    // 検証
    expect(result.current.session).toBeUndefined();
  });

  test("use_session_info_when_embedded", async () => {
    // 準備
    const data = document.createElement("script");
    data.id = EMBEDDED_DATA_ID;
    data.type = "application/json";
    data.textContent = "{}";
    document.body.append(data);
    resetEmbeddedDataForTest();
    onTestFinished(() => {
      data.remove();
      resetEmbeddedDataForTest();
    });
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ session: useSessionInfo({ offline: true }) }) });
    // 検証
    expect(result.current.session).toBeUndefined();
  });

  // 開いた時点で今の時刻にし、開いている間のみ 1 分ごとに進める（正常系）
  test("use_session_info_when_time_passed", async () => {
    // 準備
    replySession(WORKING);
    const { result } = await renderInfo();
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"], now: new Date("2027-06-01T00:00:00Z") });
    const minutes = (): string | undefined => result.current.session?.now.toISOString().slice(11, 16);
    // 実行
    act(() => { result.current.session?.onOpenChange(true); });
    const opened = minutes();
    act(() => { vi.advanceTimersByTime(60_000); });
    const passed = minutes();
    act(() => { result.current.session?.onOpenChange(false); });
    act(() => { vi.advanceTimersByTime(120_000); });
    // 検証
    expect([opened, passed, minutes()]).toEqual(["00:00", "00:01", "00:01"]);
  });
});
