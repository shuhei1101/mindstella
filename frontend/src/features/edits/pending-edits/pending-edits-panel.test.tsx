import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { stubEdits } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";

const EDIT = { id: "E-1", target: "D-1", op: "set", key: "answer", value: "答え", before: null, created: "2026-11-01T00:00:00+00:00" };

describe("PendingEditsPanel", () => {
  // 取り消す（正常系）
  test("pending_edits_panel", async () => {
    // 準備
    stubEdits([EDIT]);
    const removed = vi.fn(() => HttpResponse.json({ removed: ["E-1"], count: 0 }));
    server.use(http.delete("/api/edits/E-1", removed));
    renderRoute("/?tab=decisions&panel=pending");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: /取り消す/ }));
    // 検証
    await waitFor(() => expect(removed).toHaveBeenCalled());
  });

  // 書き込めない編集（異常系）
  test("pending_edits_panel_when_blocked", async () => {
    // 準備
    stubEdits([EDIT]);
    server.use(http.post("/api/edits/save", () => HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "書き込めません", blocked: [{ id: "E-1", reason: "changed", detail: "溜めた後に書き換わりました", refs: [] }] }, { status: 409, headers: { "Content-Type": "application/problem+json" } })));
    renderRoute("/?tab=decisions&panel=pending");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "まとめて保存する" }));
    // 検証
    expect(await screen.findByText("溜めた後に書き換わりました")).toBeInTheDocument();
  });

  // ローカルルールの編集の行（正常系）
  test("pending_edits_panel_when_local_rule", async () => {
    // 準備
    stubEdits([{ id: "E-1", target: "local-rule", op: "set", key: "body", value: "| 対象 |\n", before: null, base: null, created: "2026-11-01T00:00:00+00:00" }]);
    // 実行
    renderRoute("/?tab=decisions&panel=pending");
    // 検証
    expect(await screen.findByRole("button", { name: "ローカルルール「CLAUDE.md」を開く" })).toBeInTheDocument();
  });
});

describe("PendingEditsPanel Esc", () => {
  // 閉じるボタンのツールチップと Esc（正常系）
  test("pending_edits_panel_when_escape", async () => {
    // 準備
    stubEdits([EDIT]);
    renderRoute("/?tab=decisions&panel=pending");
    const button = await screen.findByRole("button", { name: "保存待ちの編集を閉じる" });
    const tooltip = button.getAttribute("data-tooltip");
    const keys = button.getAttribute("aria-keyshortcuts");
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(tooltip).toBe("閉じる（Esc）");
    expect(keys).toBe("Escape");
    await waitFor(() => { expect(new URLSearchParams(window.location.search).has("panel")).toBe(false); });
  });
});
