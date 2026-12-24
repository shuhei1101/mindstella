import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { useSessionAccount } from "@/features/settings/workspace-settings/use-session-account";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

/** 画面の MindStella のセッションの状態の既定 */
const BASE = { status: "running", last_error: null, waiting: 0, warnings: [], account: "/a", specified_account: null };

describe("useSessionAccount", () => {
  // 状態から props を組み立てる（正常系）
  test.each([
    { name: "running", reply: BASE, expected: { account: "/a", specified: false, switchFailure: null } },
    { name: "none", reply: { ...BASE, status: "none", account: null }, expected: { account: null, specified: false, switchFailure: null } },
    { name: "switch_failed", reply: { ...BASE, specified_account: "/a", last_error: "account_switch: x" }, expected: { account: "/a", specified: true, switchFailure: "x" } },
  ])("use_session_account ($name)", async ({ reply, expected }) => {
    // 準備
    server.use(http.get("*/api/session", () => HttpResponse.json(reply)));
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: useSessionAccount });
    // 検証
    await waitFor(() => { expect({ account: result.current.account, specified: result.current.specified, switchFailure: result.current.switchFailure }).toEqual(expected); });
  });

  // 422 のとき error に detail を入れる（異常系）
  test("use_session_account_when_refused", async () => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.get("*/api/session", () => HttpResponse.json(BASE)),
      http.post("*/api/session/restart", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ type: "about:blank", title: "Unprocessable Content", status: 422, detail: "アカウントが見つかりません", stage: "account" }, { status: 422, headers: { "Content-Type": "application/problem+json" } });
      }),
    );
    const { result } = await renderPreviewHook({ path: "/", useHook: useSessionAccount });
    const onAccepted = vi.fn();
    // 実行
    act(() => { result.current.onRestart({ request: { account: "~/missing", resume: false }, onAccepted }); });
    // 検証
    await waitFor(() => { expect(result.current.error).toBe("アカウントが見つかりません"); });
    expect(bodies).toEqual([{ account: "~/missing", resume: false }]);
    expect(onAccepted).not.toHaveBeenCalled();
  });
});
