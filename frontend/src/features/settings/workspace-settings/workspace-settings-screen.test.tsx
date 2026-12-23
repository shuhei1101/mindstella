import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { completeLibrary, failLibraries, getLibrary, holdLibraries, releaseLibraries } from "@/testing/libraries";
import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

describe("WorkspaceSettingsScreen", () => {
  // 題名を溜める（正常系）
  test("workspace_settings_screen", async () => {
    // 準備
    const posted = vi.fn<(body: unknown) => Response>(() => HttpResponse.json({ id: "E-1", target: "settings", count: 1 }, { status: 201 }));
    server.use(http.post("/api/edits", async ({ request }) => posted(await request.json())));
    renderRoute("/?tab=settings");
    const title = await screen.findByRole("textbox", { name: "題名" });
    // 実行
    await userEvent.clear(title);
    await userEvent.type(title, "画面の編集");
    await userEvent.tab();
    // 検証
    await waitFor(() => expect(posted).toHaveBeenCalledWith({ op: "setting", target: "settings", key: "summary", value: "画面の編集" }));
  });

  // 音声入力のまとまり（正常系）
  test("workspace_settings_screen_when_transcription", async () => {
    // 準備
    const posted = vi.fn<(body: unknown) => Response>(() => HttpResponse.json({ id: "E-1", target: "settings", count: 1 }, { status: 201 }));
    server.use(
      http.post("/api/edits", async ({ request }) => posted(await request.json())),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: ["一般", "開発"], action: "send", preset: null })),
    );
    const { unmount } = renderRoute("/?tab=settings");
    // 実行
    const radios = await screen.findAllByRole("radio", { name: /レビュー中に追加する|入力欄へ挿入する|送信/ });
    expect(radios.map((radio) => radio.getAttribute("value"))).toEqual(["review", "insert", "send"]);
    expect(screen.getByRole("radio", { name: "レビュー中に追加する" })).toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: "送信" }));
    await waitFor(() => expect(posted).toHaveBeenCalledWith({ op: "setting", target: "settings", key: "transcription", value: { action: "send", preset: null } }));
    unmount();
    server.use(http.get("/api/transcription", () => HttpResponse.json({ available: false, reason: "stopped", detail: "x", presets: [], action: "send", preset: null })));
    renderRoute("/?tab=settings");
    const select = await screen.findByRole("combobox", { name: "用語集のプリセット" });
    // 検証
    await waitFor(() => expect(select).toBeDisabled());
    expect(screen.getByText("文字起こしのサービスが起動していないため、候補を取得できません。サービスを起動してから設定の画面を再度開いてください。")).toBeInTheDocument();
  });

  // 挙動とプリセットを続けて選ぶ（正常系）
  test("workspace_settings_screen_when_transcription_chosen_in_a_row", async () => {
    // 準備（保存待ちの編集の一覧は空のままにし、記録の値が変わらない間に続けて選ぶ）
    const posted = vi.fn<(body: unknown) => Response>(() => HttpResponse.json({ id: "E-1", target: "settings", count: 1 }, { status: 201 }));
    server.use(
      http.post("/api/edits", async ({ request }) => posted(await request.json())),
      http.get("/api/transcription", () => HttpResponse.json(AVAILABLE_TRANSCRIPTION)),
    );
    renderRoute("/?tab=settings");
    const select = await screen.findByRole("combobox", { name: "用語集のプリセット" });
    await waitFor(() => expect(select).toBeEnabled());
    // 実行
    await userEvent.click(screen.getByRole("radio", { name: "送信" }));
    await userEvent.selectOptions(select, "一般");
    // 検証
    await waitFor(() => expect(posted).toHaveBeenCalledTimes(2));
    expect(posted).toHaveBeenLastCalledWith({ op: "setting", target: "settings", key: "transcription", value: { action: "send", preset: "一般" } });
  });

  // 保存待ちの編集が変わった後の選択（正常系）
  test("workspace_settings_screen_when_transcription_choice_outdated", async () => {
    // 準備（溜めた transcription を保存待ちの編集の一覧に入れ、題名を溜めると取り消した後の空の一覧にする）
    let items: unknown[] = [];
    const posted = vi.fn<(body: unknown) => Response>((body) => {
      const edit = body as { key: string; value: unknown };
      items = edit.key === "transcription" ? [{ id: "E-1", target: "settings", op: "setting", key: "transcription", value: edit.value, before: null, created: "2026-11-12T00:00:00+00:00" }] : [];
      return HttpResponse.json({ id: "E-1", target: "settings", count: items.length }, { status: 201 });
    });
    server.use(
      http.post("/api/edits", async ({ request }) => posted(await request.json())),
      http.get("/api/edits", () => HttpResponse.json({ items, count: items.length })),
      http.get("/api/transcription", () => HttpResponse.json(AVAILABLE_TRANSCRIPTION)),
    );
    renderRoute("/?tab=settings");
    const select = await screen.findByRole("combobox", { name: "用語集のプリセット" });
    await waitFor(() => expect(select).toBeEnabled());
    await userEvent.click(screen.getByRole("radio", { name: "送信" }));
    // 文字起こし後の挙動の名前の右に保存待ちのマーカーが付くまで待つ
    const actionField = () => document.querySelector('[data-key="transcription"]');
    await waitFor(() => expect(actionField()).toHaveTextContent("保存待ち"));
    const title = screen.getByRole("textbox", { name: "題名" });
    await userEvent.clear(title);
    await userEvent.type(title, "画面の編集");
    await userEvent.tab();
    await waitFor(() => expect(actionField()).not.toHaveTextContent("保存待ち"));
    // 実行
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "用語集のプリセット" }), "一般");
    // 検証
    await waitFor(() => expect(posted).toHaveBeenLastCalledWith({ op: "setting", target: "settings", key: "transcription", value: { action: "review", preset: "一般" } }));
  });
  // 関連する場所を `<mdmark-table>` で描き、削除のボタンで行を除く（正常系）
  test("workspace_settings_screen_when_links_table", async () => {
    // 準備
    stubRecords({ settings: { ...RECORDS.settings, links: [{ title: "設計", url: "https://example.com/a" }, { title: "議事録", url: "https://example.com/b" }] } });
    const posted = vi.fn<(body: unknown) => Response>(() => HttpResponse.json({ id: "E-1", target: "settings", count: 1 }, { status: 201 }));
    server.use(http.post("/api/edits", async ({ request }) => posted(await request.json())));
    const { container } = renderRoute("/?tab=settings");
    const table = await waitFor(() => {
      const found = container.querySelector<HTMLElement & { rows: { key: string; values: Record<string, string | null> }[] }>("mdmark-table");
      if (found === null) throw new Error("mdmark-table がまだ無い");
      return found;
    });
    // 検証（行）
    expect(table.rows).toEqual([
      { key: "0", values: { title: "設計", url: "https://example.com/a" } },
      { key: "1", values: { title: "議事録", url: "https://example.com/b" } },
    ]);
    expect(await screen.findByRole("textbox", { name: "1 行目の表示名" })).toHaveValue("設計");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "1 行目を削除" }));
    // 検証（削除）
    await waitFor(() => expect(posted).toHaveBeenCalledWith({ op: "setting", target: "settings", key: "links", value: [{ title: "議事録", url: "https://example.com/b" }] }));
  });

  // 圧縮の後に注入する文書を並べ替え・追加・削除して溜める（正常系）
  test("workspace_settings_screen_when_compact_docs", async () => {
    // 準備
    stubRecords({ settings: { ...RECORDS.settings, compact_docs: ["a.md", "b.md"] } });
    const posted = vi.fn<(body: unknown) => Response>(() => HttpResponse.json({ id: "E-1", target: "settings", count: 1 }, { status: 201 }));
    server.use(http.post("/api/edits", async ({ request }) => posted(await request.json())));
    renderRoute("/?tab=settings");
    const group = await screen.findByRole("group", { name: "圧縮の後に注入する文書" });
    const compactPosts = () => posted.mock.calls.map(([body]) => body).filter((body) => (body as { key?: string }).key === "compact_docs");
    expect(await within(group).findByRole("textbox", { name: "1 行目のパス" })).toHaveValue("a.md");
    // 実行（2 行目を上へ移動）
    await userEvent.click(within(group).getByRole("button", { name: "2 行目を上へ移動" }));
    // 検証
    await waitFor(() => expect(compactPosts().at(-1)).toEqual({ op: "setting", target: "settings", key: "compact_docs", value: ["b.md", "a.md"] }));
    // 実行（空の行を追加して離れる）
    const before = compactPosts().length;
    await userEvent.click(screen.getByRole("button", { name: "文書を追加" }));
    const added = await within(group).findByRole("textbox", { name: "3 行目のパス" });
    await userEvent.click(added);
    await userEvent.tab();
    // 検証
    expect(compactPosts()).toHaveLength(before);
    // 実行（追加した行にパスを入れて離れる）
    await userEvent.type(added, "c.md");
    await userEvent.tab();
    // 検証
    await waitFor(() => expect(compactPosts().at(-1)).toEqual({ op: "setting", target: "settings", key: "compact_docs", value: ["a.md", "b.md", "c.md"] }));
    // 実行（1 行目を削除）
    await userEvent.click(within(group).getByRole("button", { name: "1 行目を削除" }));
    // 検証
    await waitFor(() => expect(compactPosts().at(-1)).toEqual({ op: "setting", target: "settings", key: "compact_docs", value: ["b.md"] }));
  });
});

describe("WorkspaceSettingsScreen tooltips", () => {
  // 表の行のボタンのツールチップ（正常系）
  test("workspace_settings_screen_when_row_button_title", async () => {
    // 準備
    stubRecords({ settings: { ...RECORDS.settings, links: [{ title: "設計", url: "https://example.com/" }], compact_docs: ["a.md", "b.md"] } });
    // 実行
    renderRoute("/?tab=settings");
    await screen.findByRole("button", { name: "2 行目を上へ移動" });
    await waitFor(() => { expect(screen.getAllByRole("button", { name: "1 行目を削除" })).toHaveLength(2); });
    // 検証
    const buttons = screen.getAllByRole("button", { name: /行目を(削除|上へ移動|下へ移動)$/ });
    expect(buttons).toHaveLength(7);
    for (const button of buttons) expect(button).toHaveAttribute("data-tooltip", button.getAttribute("aria-label"));
  });
});

describe("WorkspaceSettingsScreen library loading", () => {
  // mdmark を待つ間に、表ごとの読み込み中の表示を出す（正常系）
  test.each([
    { name: "completed", failed: false },
    { name: "failed", failed: true },
  ])("workspace_settings_screen_when_library_loading ($name)", async ({ failed }) => {
    // 準備
    vi.useFakeTimers({ shouldAdvanceTime: true });
    stubRecords({ settings: { ...RECORDS.settings, links: [{ title: "設計", url: "https://example.com/" }, { title: "資料", url: "https://example.com/docs" }], compact_docs: ["a.md", "b.md"] } });
    holdLibraries(["mdmark"]);
    const { container } = renderRoute("/?tab=settings");
    const title = await screen.findByRole("textbox", { name: "題名" });
    const texts = (): (string | null)[] => ["links", "compact_docs"].map((key) => container.querySelector(`[data-key="${key}"] [role="status"]`)?.textContent ?? null);
    // 実行
    act(() => { vi.advanceTimersByTime(1000); });
    // 検証
    expect(texts()).toEqual(["関連する場所を読み込んでいます", "注入する文書を読み込んでいます"]);
    expect(title).toBeEnabled();
    // 実行
    if (failed) failLibraries(["mdmark"]);
    act(() => { completeLibrary({ name: "mdmark", library: failed ? null : getLibrary("mdmark") }); });
    // 検証
    expect(texts()).toEqual([null, null]);
    expect(container.querySelectorAll("mdmark-table")).toHaveLength(failed ? 0 : 2);
    expect(screen.queryAllByText(/^mdmark を読み込めないため、/)).toHaveLength(failed ? 2 : 0);
    // 後始末
    act(() => { releaseLibraries(); });
    vi.useRealTimers();
  });
});

/** 文字起こしのサービスが使用でき、用語集のプリセットの候補を持つ『文字起こしの可否』 */
const AVAILABLE_TRANSCRIPTION = { available: true, reason: null, detail: null, presets: ["一般", "開発"], action: "send", preset: null };
