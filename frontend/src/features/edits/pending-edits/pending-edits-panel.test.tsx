import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { PendingEditsPanel } from "@/features/edits/pending-edits/pending-edits-panel";
import { useEscapeClose } from "@/shared/hooks/use-escape-close";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRecords } from "@/shared/hooks/use-records";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { CLAUDE_MD_FILES } from "@/testing/msw/claude-md";
import { stubEdits } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter, renderRoute } from "@/testing/render";

/** 上のフォルダの CLAUDE.md の向け先 */
const VIDEO_TARGET = CLAUDE_MD_FILES.find((file) => file.id === "video")?.target ?? "";

const EDIT = { id: "E-1", target: "D-1", op: "set", key: "answer", value: "答え", before: null, created: "2026-11-01T00:00:00+00:00" };

afterEach(() => {
  // 書き込めない編集の記録を、次のテストへ残さない
  useEditSessionStore.getState().setBlocked([]);
});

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
    await waitFor(() => { expect(removed).toHaveBeenCalled(); });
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

  // 書き込めない編集の後に、ほかの書き込みとの競合で中止された場合は、今回の理由のみを表示する（異常系）
  test("pending_edits_panel_when_concurrent_write_after_blocked", async () => {
    // 準備
    stubEdits([EDIT]);
    const base = { type: "about:blank", title: "Conflict", status: 409 };
    const replies = [
      { ...base, detail: "書き込めません", blocked: [{ id: "E-1", reason: "changed", detail: "溜めた後に書き換わりました", refs: [] }] },
      { ...base, detail: "記録がほかから書き換えられました: decisions.yaml" },
    ];
    server.use(http.post("/api/edits/save", () => HttpResponse.json(replies.shift(), { status: 409, headers: { "Content-Type": "application/problem+json" } })));
    renderRoute("/?tab=decisions&panel=pending");
    await userEvent.click(await screen.findByRole("button", { name: "まとめて保存する" }));
    await screen.findByText("溜めた後に書き換わりました");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "まとめて保存する" }));
    // 検証
    expect(await screen.findByText("保存できませんでした。記録がほかから書き換えられました: decisions.yaml")).toBeInTheDocument();
    expect(screen.queryByText("溜めた後に書き換わりました")).not.toBeInTheDocument();
  });

  // CLAUDE.md の編集の行（正常系）
  test.each([
    { name: "local", target: "local-rule", heading: "ワークスペース「CLAUDE.local.md」を開く", texts: ["ワークスペース", "CLAUDE.local.md"], opens: true },
    { name: "ancestor", target: VIDEO_TARGET, heading: "上のフォルダ「video_creation/CLAUDE.md」を開く", texts: ["上のフォルダ", "video_creation/CLAUDE.md"], opens: true },
    { name: "not_applied", target: "claude-md:/x/rules.md", heading: "CLAUDE.md「rules.md」を開く", texts: ["CLAUDE.md", "rules.md"], opens: false },
  ])("pending_edits_panel_when_claude_md ($name)", async ({ target, heading, texts, opens }) => {
    // 準備
    stubEdits([{ id: "E-1", target, op: "set", key: "body", value: "| 対象 |\n", before: null, base: null, created: "2026-11-01T00:00:00+00:00" }]);
    // 実行
    renderRoute("/?tab=decisions&panel=pending");
    // 検証
    const panel = await screen.findByRole("complementary", { name: "保存待ちの編集" });
    await waitFor(() => { expect(within(panel).getByRole("heading", { level: 3 })).toHaveTextContent(texts.join("")); });
    expect(within(panel).queryByRole("button", { name: heading }) !== null).toBe(opens);
    expect(within(panel).getByRole("button", { name: `${texts[1] ?? ""} の本文の編集を取り消す` })).toBeEnabled();
  });

  // 値が数値の設定の行（正常系）
  test("pending_edits_panel_when_number_setting", async () => {
    // 準備
    stubEdits([{ id: "E-1", target: "settings", op: "setting", key: "history_limit", value: 20, before: 10, created: "2026-11-01T00:00:00+00:00" }]);
    // 実行
    renderRoute("/?tab=decisions&panel=pending");
    // 検証
    expect(await screen.findByText("20")).toBeInTheDocument();
    expect(screen.getByText("10")).toBeInTheDocument();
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

/** 保存待ちのパネルを、編集がある間だけ出すトップバーのボタンの代わりのボタンの横に描く */
const PanelHost = ({ inert = false }: { inert?: boolean }) => {
  const { search, setPanel } = usePreviewSearch();
  const { rawIndex, edits } = useRecords();
  useEscapeClose({ raised: false, overlapsLeft: false, ruleShown: false });
  return (
    <>
      {edits.length === 0 ? null : <button type="button" data-focus="open:pending">保存待ちを開く</button>}
      <button type="button">外のボタン</button>
      <main />
      {rawIndex !== null && search.panel === "pending" ? <PendingEditsPanel edits={edits} index={rawIndex} lookup={() => null} onClose={() => { setPanel(undefined); }} onOpen={vi.fn()} inert={inert} /> : null}
    </>
  );
};

describe("PendingEditsPanel focus", () => {
  // 閉じた後に、保存待ちのボタンへフォーカスを移す（正常系）
  test.each([
    { name: "button", close: async () => { await userEvent.click(screen.getByRole("button", { name: "保存待ちの編集を閉じる" })); }, saved: false },
    { name: "escape", close: async () => { await userEvent.keyboard("{Escape}"); }, saved: false },
    { name: "scrim", close: async () => { await userEvent.click(document.querySelector("[data-scrim]") ?? document.body); }, saved: false },
    { name: "saved", close: async () => { await userEvent.click(screen.getByRole("button", { name: "まとめて保存する" })); }, saved: true },
  ])("pending_edits_panel_when_closed ($name)", async ({ close, saved }) => {
    // 準備
    stubEdits([EDIT]);
    server.use(http.post("/api/edits/save", () => {
      stubEdits([]);
      return HttpResponse.json({ set: "V-1", at: "2026-11-04T02:21:00+00:00", added: [], changed: [], removed: [], settings: [], claude_md: [] });
    }));
    await renderInPreviewRouter({ path: "/?panel=pending", ui: <PanelHost /> });
    await screen.findByRole("button", { name: "保存待ちを開く" });
    await waitFor(() => { expect(screen.getByRole("heading", { name: "保存待ち" })).toHaveFocus(); });
    // 実行
    await close();
    // 検証
    await waitFor(() => { expect(saved ? screen.getByRole("main") : screen.getByRole("button", { name: "保存待ちを開く" })).toHaveFocus(); });
    expect(screen.queryByRole("complementary", { name: "保存待ちの編集" })).toBeNull();
  });

  const EDITS = [
    { ...EDIT, id: "E-1", target: "T-1", key: "reason", value: "理由" },
    { ...EDIT, id: "E-2", target: "T-1", key: "purpose", value: "目的" },
    { ...EDIT, id: "E-3", target: "T-2", key: "reason", value: "理由" },
  ];
  const cancelOf = (id: string): HTMLElement => document.querySelector<HTMLElement>(`#pe-row-${id} > button`) as HTMLElement;
  /** 取り消しの応答を遅らせ、応答したら保存待ちから除く */
  const stubCancel = ({ failed }: { failed: boolean }): void => {
    let edits = EDITS;
    server.use(
      http.get("*/api/edits", () => HttpResponse.json({ items: edits, count: edits.length })),
      http.delete("*/api/edits/:id", async ({ params }) => {
        await delay(50);
        if (failed) return HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "取り消せません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } });
        edits = edits.filter(({ id }) => id !== params["id"]);
        return HttpResponse.json({ removed: [params["id"]], count: edits.length });
      }),
    );
  };

  // 取り消した後に、次の行の取り消すボタンへフォーカスを移す（正常系）
  test.each<{ name: string; id: string; failed?: boolean; meanwhile?: () => Promise<void>; focused: () => HTMLElement }>([
    { name: "next", id: "E-1", focused: () => cancelOf("E-2") },
    { name: "next_group", id: "E-2", focused: () => cancelOf("E-3") },
    { name: "last", id: "E-3", focused: () => screen.getByRole("heading", { name: "保存待ち" }) },
    { name: "failed", id: "E-1", failed: true, focused: () => cancelOf("E-1") },
    {
      name: "moved",
      id: "E-1",
      meanwhile: () => {
        act(() => { screen.getByRole("button", { name: "保存待ちの編集を閉じる" }).focus(); });
        return Promise.resolve();
      },
      focused: () => screen.getByRole("button", { name: "保存待ちの編集を閉じる" }),
    },
    {
      name: "closed",
      id: "E-1",
      meanwhile: async () => {
        await userEvent.click(screen.getByRole("button", { name: "保存待ちの編集を閉じる" }));
        await userEvent.click(screen.getByRole("button", { name: "外のボタン" }));
      },
      focused: () => screen.getByRole("button", { name: "外のボタン" }),
    },
  ])("pending_edits_panel_when_canceled_focus ($name)", async ({ id, failed = false, meanwhile, focused }) => {
    // 準備
    stubCancel({ failed });
    const settled = vi.fn();
    server.events.on("response:mocked", ({ request }) => { if (request.method === "DELETE") settled(); });
    await renderInPreviewRouter({ path: "/?panel=pending", ui: <PanelHost /> });
    await waitFor(() => { expect(cancelOf(id)).not.toBeNull(); });
    await waitFor(() => { expect(screen.getByRole("heading", { name: "保存待ち" })).toHaveFocus(); });
    // 実行
    await userEvent.click(cancelOf(id));
    await meanwhile?.();
    await waitFor(() => { expect(settled).toHaveBeenCalled(); });
    await act(() => delay(50));
    // 検証
    await waitFor(() => { expect(focused()).toHaveFocus(); });
    server.events.removeAllListeners();
  });

  // 書き込めない編集の知らせから、その行の取り消すボタンへ移る（正常系）
  test("pending_edits_panel_when_blocked_row_focus", async () => {
    // 準備
    stubEdits([{ ...EDIT, id: "E-1", target: "T-1", op: "item-remove", key: null, value: null }]);
    await renderInPreviewRouter({ path: "/?panel=pending", ui: <PanelHost /> });
    await waitFor(() => { expect(cancelOf("E-1")).not.toBeNull(); });
    act(() => { useEditSessionStore.getState().setBlocked([{ id: "E-1", reason: "referenced", detail: "参照されています", refs: ["D-1"] }]); });
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "T-1 の項目を削除" }));
    // 検証
    expect(screen.getByRole("button", { name: "D-1" })).toBeInTheDocument();
    expect(cancelOf("E-1")).toHaveFocus();
  });

  // 右のパネルの後ろになった間は操作できない（正常系）
  test.each([true, false])("pending_edits_panel_when_inert (%s)", async (inert) => {
    // 準備
    stubEdits([EDIT]);
    // 実行
    await renderInPreviewRouter({ path: "/?panel=pending", ui: <PanelHost inert={inert} /> });
    // 検証
    expect((await screen.findByRole("complementary", { name: "保存待ちの編集" })).hasAttribute("inert")).toBe(inert);
  });
});
