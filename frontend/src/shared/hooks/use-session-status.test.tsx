import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, test } from "vitest";

import type { SessionStatusReply } from "@/shared/api/generated/model";
import type { SessionStatus } from "@/shared/components/session-status-banner";
import { toSessionStatus, useSessionStatus } from "@/shared/hooks/use-session-status";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

describe("toSessionStatus", () => {
  // 応答をバーの状態にする（正常系）
  test.each([
    { name: "restarting", response: { status: "restarting", last_error: null, waiting: 2, warnings: [], account: null, specified_account: null, closed: false, background_tasks: [], session_crons: [], unidentified: false }, retrying: false, warningClosed: false, expected: { kind: "restarting", waiting: 2 } },
    { name: "failed", response: { status: "crashed", last_error: "x", waiting: 0, warnings: [], account: null, specified_account: null, closed: false, background_tasks: [], session_crons: [], unidentified: false }, retrying: true, warningClosed: false, expected: { kind: "failed", reason: "x", retrying: true } },
    { name: "crashed_without_error", response: { status: "crashed", last_error: null, waiting: 0, warnings: [], account: null, specified_account: null, closed: false, background_tasks: [], session_crons: [], unidentified: false }, retrying: false, warningClosed: false, expected: { kind: "running" } },
    { name: "launch_record_missing", response: { status: "running", last_error: null, waiting: 0, warnings: ["launch_record_missing"], account: null, specified_account: null, closed: false, background_tasks: [], session_crons: [], unidentified: false }, retrying: false, warningClosed: false, expected: { kind: "launch_record_missing" } },
    { name: "warning_closed", response: { status: "running", last_error: null, waiting: 0, warnings: ["launch_record_missing"], account: null, specified_account: null, closed: false, background_tasks: [], session_crons: [], unidentified: false }, retrying: false, warningClosed: true, expected: { kind: "running" } },
  ] as const)("to_session_status: $name", ({ response, retrying, warningClosed, expected }) => {
    expect(toSessionStatus({ response: { ...response, warnings: [...response.warnings], background_tasks: [], session_crons: [] }, retrying, warningClosed, reopening: false, reopenError: null })).toEqual(expected);
  });

  // クローズをほかの状態より先に出す（正常系）
  test.each([
    { name: "stopped", response: { status: "stopped", last_error: null, waiting: 0, warnings: [], account: null, specified_account: null, closed: true, background_tasks: [], session_crons: [], unidentified: false }, reopening: false, reopenError: null, expected: { kind: "closed", reopening: false, error: null } },
    { name: "reopening", response: { status: "crashed", last_error: "x", waiting: 0, warnings: [], account: null, specified_account: null, closed: true, background_tasks: [], session_crons: [], unidentified: false }, reopening: true, reopenError: null, expected: { kind: "closed", reopening: true, error: null } },
    { name: "reopen_failed", response: { status: "stopped", last_error: null, waiting: 0, warnings: [], account: null, specified_account: null, closed: true, background_tasks: [], session_crons: [], unidentified: false }, reopening: false, reopenError: "project-index へつながりません", expected: { kind: "closed", reopening: false, error: "project-index へつながりません" } },
  ] as const)("to_session_status_when_closed: $name", ({ response, reopening, reopenError, expected }) => {
    expect(toSessionStatus({ response: { ...response, warnings: [...response.warnings], background_tasks: [], session_crons: [] }, retrying: false, warningClosed: false, reopening, reopenError })).toEqual(expected);
  });

  // 待っている作業と確認できないことを、優先順位のとおりに選ぶ（正常系）
  test.each<{ name: string; changes: Partial<SessionStatusReply>; warningClosed: boolean; expected: SessionStatus }>([
    {
      name: "waiting",
      changes: {},
      warningClosed: false,
      expected: {
        kind: "waiting",
        items: [
          { kind: "task", id: "t1", name: "調査", startedAt: "2026-12-29T11:14:00+00:00" },
          { kind: "cron", id: "c1", name: "確認する", nextAt: null, schedule: "*/15 * * * *" },
        ],
      },
    },
    { name: "unidentified", changes: { unidentified: true, warnings: ["launch_record_missing"] }, warningClosed: false, expected: { kind: "unknown" } },
    { name: "launch_record_missing", changes: { warnings: ["launch_record_missing"] }, warningClosed: false, expected: { kind: "launch_record_missing" } },
    {
      name: "warning_closed",
      changes: { warnings: ["launch_record_missing"], background_tasks: [] },
      warningClosed: true,
      expected: { kind: "waiting", items: [{ kind: "cron", id: "c1", name: "確認する", nextAt: null, schedule: "*/15 * * * *" }] },
    },
    { name: "closed", changes: { closed: true, unidentified: true }, warningClosed: false, expected: { kind: "closed", reopening: false, error: null } },
  ])("to_session_status_when_waiting: $name", ({ changes, warningClosed, expected }) => {
    // 準備
    const response: SessionStatusReply = {
      status: "running",
      last_error: null,
      waiting: 0,
      warnings: [],
      account: null,
      specified_account: null,
      closed: false,
      background_tasks: [{ id: "t1", name: "調査", started_at: "2026-12-29T11:14:00+00:00" }],
      session_crons: [{ id: "c1", prompt: "確認する", schedule: "*/15 * * * *", next_at: null }],
      unidentified: false,
      ...changes,
    };
    // 実行
    const status = toSessionStatus({ response, retrying: false, warningClosed, reopening: false, reopenError: null });
    // 検証
    expect(status).toEqual(expected);
  });
});

describe("useSessionStatus", () => {
  // 状態を取得し、再起動して再取得する（正常系）
  test("use_session_status", async () => {
    // 準備
    server.use(http.get("*/api/session", () => HttpResponse.json({ status: "crashed", last_error: "x", waiting: 0, warnings: [], background_tasks: [], session_crons: [], unidentified: false })));
    const { result } = await renderPreviewHook({ path: "/", useHook: useSessionStatus });
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "failed", reason: "x", retrying: false }); });
    server.use(
      http.post("*/api/session/restart", () => HttpResponse.json({ status: "restarting", warnings: [] }, { status: 202 })),
      http.get("*/api/session", () => HttpResponse.json({ status: "restarting", last_error: null, waiting: 0, warnings: [], background_tasks: [], session_crons: [], unidentified: false })),
    );
    // 実行
    act(() => { result.current.restart(); });
    // 検証
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "restarting", waiting: 0 }); });
  });

  // 再起動の途中以外で断られた 409 は理由を出し、再起動の途中の 409 は出さない（異常系）
  test.each([
    { name: "closed", stage: "closed", expected: "クローズ済みです" },
    { name: "restarting", stage: "restarting", expected: "x" },
  ])("use_session_status_when_conflict: $name", async ({ stage, expected }) => {
    // 準備
    server.use(
      http.get("*/api/session", () => HttpResponse.json({ status: "crashed", last_error: "x", waiting: 0, warnings: [], background_tasks: [], session_crons: [], unidentified: false })),
      http.post("*/api/session/restart", () =>
        HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "クローズ済みです", stage }, { status: 409, headers: { "Content-Type": "application/problem+json" } }),
      ),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useSessionStatus });
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "failed", reason: "x", retrying: false }); });
    // 実行
    act(() => { result.current.restart(); });
    // 検証
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "failed", reason: expected, retrying: false }); });
  });

  // 閉じた警告を再起動まで出さない（正常系）
  test("use_session_status_when_warning_closed", async () => {
    // 準備
    server.use(http.get("*/api/session", () => HttpResponse.json({ status: "running", last_error: null, waiting: 0, warnings: ["launch_record_missing"], background_tasks: [], session_crons: [], unidentified: false })));
    const { result, queryClient } = await renderPreviewHook({ path: "/", useHook: useSessionStatus });
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "launch_record_missing" }); });
    // 実行
    act(() => { result.current.closeWarning(); });
    // 検証
    expect(result.current.status).toEqual({ kind: "running" });
    server.use(http.get("*/api/session", () => HttpResponse.json({ status: "restarting", last_error: null, waiting: 0, warnings: [], background_tasks: [], session_crons: [], unidentified: false })));
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "restarting", waiting: 0 }); });
    server.use(http.get("*/api/session", () => HttpResponse.json({ status: "running", last_error: null, waiting: 0, warnings: ["launch_record_missing"], background_tasks: [], session_crons: [], unidentified: false })));
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "launch_record_missing" }); });
  });

  // 開き直して状態を取得し直す（正常系）
  test("use_session_status_when_reopen", async () => {
    // 準備
    server.use(http.get("*/api/session", () => HttpResponse.json({ status: "stopped", last_error: null, waiting: 0, warnings: [], closed: true, background_tasks: [], session_crons: [], unidentified: false })));
    const { result } = await renderPreviewHook({ path: "/", useHook: useSessionStatus });
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "closed", reopening: false, error: null }); });
    let answer: () => void = () => undefined;
    const answered = new Promise<void>((resolve) => {
      answer = resolve;
    });
    server.use(
      http.post("*/api/reopen", async () => {
        await answered;
        return HttpResponse.json({ id: "W-1", reopened: true, closed: false });
      }),
      http.get("*/api/session", () => HttpResponse.json({ status: "stopped", last_error: null, waiting: 0, warnings: [], closed: false, background_tasks: [], session_crons: [], unidentified: false })),
    );
    // 実行
    act(() => { result.current.reopen(); });
    // 検証
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "closed", reopening: true, error: null }); });
    answer();
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "running" }); });
  });

  // 開き直せなければ理由を出し、もう一度押せる（異常系）
  test("use_session_status_when_reopen_failed", async () => {
    // 準備
    server.use(
      http.get("*/api/session", () => HttpResponse.json({ status: "stopped", last_error: null, waiting: 0, warnings: [], closed: true, background_tasks: [], session_crons: [], unidentified: false })),
      http.post("*/api/reopen", () =>
        HttpResponse.json({ type: "about:blank", title: "Bad Gateway", status: 502, detail: "project-index へつながりません", stage: "source" }, { status: 502, headers: { "Content-Type": "application/problem+json" } }),
      ),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useSessionStatus });
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "closed", reopening: false, error: null }); });
    // 実行
    act(() => { result.current.reopen(); });
    // 検証
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "closed", reopening: false, error: "project-index へつながりません" }); });
    let answer: () => void = () => undefined;
    const answered = new Promise<void>((resolve) => {
      answer = resolve;
    });
    server.use(
      http.post("*/api/reopen", async () => {
        await answered;
        return HttpResponse.json({ id: "W-1", reopened: true, closed: false });
      }),
    );
    act(() => { result.current.reopen(); });
    await waitFor(() => { expect(result.current.status).toEqual({ kind: "closed", reopening: true, error: null }); });
    answer();
  });
});
