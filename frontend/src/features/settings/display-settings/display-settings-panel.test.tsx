import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";

import { DisplaySettingsPanel } from "@/features/settings/display-settings/display-settings-panel";
import { useEscapeClose } from "@/shared/hooks/use-escape-close";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter, renderRoute } from "@/testing/render";

const PREFS_KEY = "mindmap-preview";
const stored = (): Record<string, unknown> => JSON.parse(localStorage.getItem(PREFS_KEY) ?? "{}") as Record<string, unknown>;

afterEach(() => {
  localStorage.clear();
});

describe("DisplaySettingsPanel", () => {
  // 種類を除外する（正常系）
  test("display_settings_panel", async () => {
    // 準備
    renderRoute("/?panel=display");
    // 実行
    await userEvent.click(await screen.findByRole("checkbox", { name: /メモ/ }));
    // 検証
    expect(stored()["kinds"]).not.toContain("notes");
  });

  // 既定に戻す（正常系）
  test("display_settings_panel_when_reset", async () => {
    // 準備
    localStorage.setItem(PREFS_KEY, JSON.stringify({ kinds: ["decisions"], theme: "dark", commentsPinned: true }));
    renderRoute("/?panel=display");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "既定に戻す" }));
    // 検証
    expect(stored()["kinds"] ?? null).toBeNull();
    expect(stored()["theme"] ?? null).toBeNull();
    expect(stored()["commentsPinned"]).toBe(true);
  });

  // 「レビューに追加」の後のフォーカスを変えて自動に戻す（正常系）
  test("display_settings_panel_when_focus_after_add", async () => {
    // 準備
    renderRoute("/?panel=display");
    const group = await screen.findByRole("group", { name: "レビューに追加した後のフォーカス" });
    // 実行
    await userEvent.click(within(group).getByRole("radio", { name: "入力欄へ戻す" }));
    // 検証
    expect(stored()["focusAfterAdd"]).toBe("input");
    expect((await screen.findByText("この端末で変えている項目")).parentElement).toHaveTextContent("レビューに追加した後のフォーカス");
    // 実行（自動に戻す）
    await userEvent.click(within(group).getByRole("radio", { name: /^自動/ }));
    // 検証
    expect(stored()["focusAfterAdd"] ?? null).toBeNull();
  });
});

describe("DisplaySettingsPanel tab order", () => {
  // 並べ替えを残し、既定の並びに戻した場合は上書きを削除する（正常系）
  test("display_settings_panel_when_tab_order", async () => {
    // 準備
    renderRoute("/?panel=display");
    (await screen.findByRole("button", { name: "資料の並び順を変更" })).focus();
    // 実行
    await userEvent.keyboard("{ArrowUp}");
    // 検証
    expect(stored()["tabOrder"]).toEqual(["docs", "decisions", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]);
    expect((await screen.findByText("この端末で変えている項目")).parentElement).toHaveTextContent("タブの並び順");
    // 実行（元の位置に戻す）
    await userEvent.keyboard("{ArrowDown}");
    // 検証
    expect(stored()["tabOrder"]).toBeNull();
    expect(screen.queryByText("この端末で変えている項目")).not.toBeInTheDocument();
  });

  // 外部の資料を資料の件数から除き、「外部」の行に出す（正常系）
  test("display_settings_panel_when_external_count", async () => {
    // 準備
    const external = { source: "ext", ref: "develop", path: "docs/a.md" };
    stubRecords({ docs: [{ id: "A-1", title: "作った資料" }, { id: "A-2", title: "外部 1", external }, { id: "A-3", title: "外部 2", external }] });
    // 実行
    renderRoute("/?panel=display");
    // 検証
    const rowOf = (tab: string): Element | null => document.querySelector(`[data-tab-row="${tab}"]`);
    await waitFor(() => expect(rowOf("docs")).toHaveTextContent(/^資料1$/));
    expect(rowOf("external")).toHaveTextContent(/^外部.*2$/);
  });
});

describe("DisplaySettingsPanel favorites", () => {
  // チェックを切り替えると保存領域が上書きと null を行き来する（正常系）
  test("display_settings_panel_when_favorites", async () => {
    // 準備
    renderRoute("/?panel=display");
    const group = await screen.findByRole("group", { name: "お気に入り" });
    const first = within(group).getByRole("checkbox", { name: "お気に入りを一番上にする" });
    const only = within(group).getByRole("checkbox", { name: "お気に入りだけを表示する" });
    // 実行・検証
    await userEvent.click(first);
    expect(stored()["favoritesFirst"]).toBe(false);
    await userEvent.click(first);
    expect(stored()["favoritesFirst"] ?? null).toBeNull();
    await userEvent.click(only);
    expect(stored()["favoritesOnly"]).toBe(true);
    await userEvent.click(only);
    expect(stored()["favoritesOnly"] ?? null).toBeNull();
  });
});

describe("DisplaySettingsPanel confirm", () => {
  const SAVE_BUTTON = "ワークスペースの既定にする";

  // 既定の保存の確認を閉じた後のフォーカス（正常系）
  test.each([
    { name: "cancel", operate: () => userEvent.click(screen.getByRole("button", { name: "取り消す" })), saved: false },
    { name: "escape", operate: () => userEvent.keyboard("{Escape}"), saved: false },
    { name: "outside", operate: () => userEvent.click(document.querySelector(".mantine-Modal-overlay") ?? document.body), saved: false },
    { name: "save", operate: () => userEvent.click(screen.getByRole("button", { name: "保存する" })), saved: true },
  ])("display_settings_panel_when_confirm_closed ($name)", async ({ operate, saved }) => {
    // 準備
    const kinds = ["decisions", "tasks"];
    localStorage.setItem(PREFS_KEY, JSON.stringify({ kinds }));
    let stored = false;
    server.use(
      http.get("*/api/records", () => HttpResponse.json(stored ? { ...RECORDS, settings: { ...RECORDS.settings, display: { visible_kinds: kinds } } } : RECORDS)),
      http.put("*/api/config/display", () => {
        stored = true;
        return HttpResponse.json({ display: { visible_kinds: kinds } });
      }),
    );
    renderRoute("/?panel=display");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_BUTTON }));
    await waitFor(() => expect(screen.getByRole("button", { name: "取り消す" })).toHaveFocus());
    // 実行
    await operate();
    // 検証
    await waitFor(() => expect(saved ? screen.getByText("表示する種類は、ワークスペースの既定と同じです。") : screen.getByRole("button", { name: SAVE_BUTTON })).toHaveFocus());
  });
});

describe("DisplaySettingsPanel Esc", () => {
  const isOpen = (): boolean => new URLSearchParams(window.location.search).get("panel") === "display";

  // 閉じるボタンのツールチップと Esc（正常系）
  test("display_settings_panel_when_escape (panel)", async () => {
    // 準備
    renderRoute("/?panel=display");
    const button = await screen.findByRole("button", { name: "表示の設定を閉じる" });
    const tooltip = button.getAttribute("data-tooltip");
    const keys = button.getAttribute("aria-keyshortcuts");
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(tooltip).toBe("閉じる（Esc）");
    expect(keys).toBe("Escape");
    await waitFor(() => { expect(isOpen()).toBe(false); });
  });

  // 既定の保存の確認のみを閉じる（正常系）
  test("display_settings_panel_when_escape (confirming)", async () => {
    // 準備
    localStorage.setItem(PREFS_KEY, JSON.stringify({ kinds: ["decisions", "tasks"] }));
    renderRoute("/?panel=display");
    await userEvent.click(await screen.findByRole("button", { name: "ワークスペースの既定にする" }));
    await waitFor(() => { expect(screen.getByRole("button", { name: "取り消す" })).toHaveFocus(); });
    // 実行
    await userEvent.keyboard("{Escape}");
    // 検証
    await waitFor(() => { expect(screen.queryByRole("button", { name: "取り消す" })).not.toBeInTheDocument(); });
    expect(isOpen()).toBe(true);
  });

  // ドラッグ中は並べ替えのみを取り消す（正常系）
  test("display_settings_panel_when_escape (dragging)", async () => {
    // 準備
    renderRoute("/?panel=display");
    const handle = await screen.findByRole("button", { name: "会話ログの並び順を変更" });
    fireEvent.pointerDown(handle, { pointerId: 1, button: 0, clientX: 280, clientY: 300 });
    fireEvent.pointerMove(document, { pointerId: 1, clientX: 280, clientY: 20 });
    // 実行
    fireEvent.keyDown(handle, { key: "Escape" });
    fireEvent.pointerUp(document, { pointerId: 1, clientX: 280, clientY: 20 });
    // 検証
    expect(stored()["tabOrder"] ?? null).toBeNull();
    expect(isOpen()).toBe(true);
  });
});

/** 表示の設定を、トップバーのボタンの代わりのボタンの横に描く */
const PanelHost = () => {
  const { search } = usePreviewSearch();
  useEscapeClose({ raised: false, overlapsLeft: false, ruleShown: false });
  return (
    <>
      <button type="button" data-focus="open:display">表示の設定を開く</button>
      <main />
      {search.panel === "display" ? <DisplaySettingsPanel /> : null}
    </>
  );
};

describe("DisplaySettingsPanel focus", () => {
  // 閉じた後に、表示の設定のボタンへフォーカスを移す（正常系）
  test.each([
    { name: "button", close: async () => { await userEvent.click(screen.getByRole("button", { name: "表示の設定を閉じる" })); } },
    { name: "escape", close: async () => { await userEvent.keyboard("{Escape}"); } },
    { name: "scrim", close: async () => { await userEvent.click(document.querySelector("[data-scrim]") ?? document.body); } },
  ])("display_settings_panel_when_closed ($name)", async ({ close }) => {
    // 準備
    await renderInPreviewRouter({ path: "/?panel=display", ui: <PanelHost /> });
    await waitFor(() => { expect(screen.getByRole("heading", { name: "表示の設定" })).toHaveFocus(); });
    // 実行
    await close();
    // 検証
    await waitFor(() => { expect(screen.getByRole("button", { name: "表示の設定を開く" })).toHaveFocus(); });
    expect(screen.queryByRole("dialog", { name: "表示の設定" })).toBeNull();
  });
});
