import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { SessionStatusBanner, type SessionStatus, type WaitingItem } from "@/shared/components/session-status-banner";

describe("SessionStatusBanner", () => {
  // 状態ごとの役割と文言を出す（正常系）
  test.each<{ name: string; status: SessionStatus; role: string | null; text: string }>([
    { name: "restarting", status: { kind: "restarting", waiting: 2 }, role: "status", text: "送信したコメント 2 件は、準備ができてから入力します。" },
    { name: "failed", status: { kind: "failed", reason: "空いたアカウントがありません。", retrying: false }, role: "alert", text: "空いたアカウントがありません。" },
    { name: "retrying", status: { kind: "failed", reason: "空いたアカウントがありません。", retrying: true }, role: "alert", text: "再起動中" },
    { name: "launch_record_missing", status: { kind: "launch_record_missing" }, role: "alert", text: "追加の MCP とプラグインの記録がありません" },
    { name: "running", status: { kind: "running" }, role: null, text: "" },
  ])("session_status_banner: $name", ({ status, role, text }) => {
    // 実行
    const { container } = render(<SessionStatusBanner status={status} onRestart={vi.fn()} onClose={vi.fn()} />);
    // 検証
    expect(container.firstElementChild?.getAttribute("role") ?? null).toBe(role);
    expect(container.textContent).toContain(text);
  });

  // 「再起動中」の間は押せない（正常系）
  test("session_status_banner_when_retrying", () => {
    // 実行
    render(<SessionStatusBanner status={{ kind: "failed", reason: "x", retrying: true }} onRestart={vi.fn()} onClose={vi.fn()} />);
    // 検証
    expect(screen.getByRole("button", { name: /再起動中/ })).toBeDisabled();
  });

  // 再起動と閉じるを伝える（正常系）
  test("session_status_banner_when_clicked", async () => {
    // 準備
    const onRestart = vi.fn();
    const onClose = vi.fn();
    const { rerender } = render(<SessionStatusBanner status={{ kind: "failed", reason: "x", retrying: false }} onRestart={onRestart} onClose={onClose} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "再起動" }));
    rerender(<SessionStatusBanner status={{ kind: "launch_record_missing" }} onRestart={onRestart} onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: "警告を閉じる" }));
    // 検証
    expect(onRestart).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // クローズの見出し・本文・開き直しのボタンを出す（正常系）
  test.each<{ name: string; status: SessionStatus; role: string; texts: string[]; button: string; disabled: boolean }>([
    {
      name: "closed",
      status: { kind: "closed", reopening: false, error: null },
      role: "status",
      texts: ["クローズしています", "送信したコメントはスレッドに残ります。開き直した後にコメントを送信すると、MindStella のセッションが起動して取り込みます。"],
      button: "開き直す",
      disabled: false,
    },
    { name: "reopening", status: { kind: "closed", reopening: true, error: null }, role: "status", texts: ["クローズしています"], button: "開き直し中", disabled: true },
    {
      name: "reopen_failed",
      status: { kind: "closed", reopening: false, error: "project-index へつながりません" },
      role: "alert",
      texts: ["開き直せませんでした", "project-index へつながりません", "ワークスペースはクローズしたままです。"],
      button: "開き直す",
      disabled: false,
    },
  ])("session_status_banner_when_closed: $name", ({ status, role, texts, button, disabled }) => {
    // 実行
    render(<SessionStatusBanner status={status} onReopen={vi.fn()} />);
    // 検証
    const bar = screen.getByRole(role);
    expect(texts.filter((text) => !bar.textContent.includes(text))).toEqual([]);
    expect(screen.getByRole("button", { name: button }).hasAttribute("disabled")).toBe(disabled);
  });

  // 開き直しを伝える（正常系）
  test("session_status_banner_when_reopen_clicked", async () => {
    // 準備
    const onReopen = vi.fn();
    render(<SessionStatusBanner status={{ kind: "closed", reopening: false, error: null }} onReopen={onReopen} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "開き直す" }));
    // 検証
    expect(onReopen).toHaveBeenCalledTimes(1);
  });

  // 待っている作業の件数を表示し、一覧を開閉する（正常系）
  test.each<{ name: string; items: WaitingItem[]; heading: string; rows: string[] }>([
    {
      name: "tasks_and_cron",
      items: [
        { kind: "task", id: "t1", name: "調査", startedAt: "2026-12-29T11:14:00+00:00" },
        { kind: "task", id: "t2", name: "テスト", startedAt: "2026-12-29T11:20:00+00:00" },
        { kind: "cron", id: "c1", name: "確認する", nextAt: "2026-12-29T11:45:00+00:00", schedule: "*/15 * * * *" },
      ],
      heading: "バックグラウンド待ち 3 件",
      rows: ["調査12/29 20:14 開始", "テスト12/29 20:20 開始", "確認する12/29 20:45 実行予定"],
    },
    {
      name: "cron_without_next",
      items: [{ kind: "cron", id: "c1", name: "確認する", nextAt: null, schedule: "*/15 * * * *" }],
      heading: "バックグラウンド待ち 1 件",
      rows: ["確認する予約 */15 * * * *"],
    },
  ])("session_status_banner_when_waiting: $name", async ({ items, heading, rows }) => {
    // 準備
    render(<SessionStatusBanner status={{ kind: "waiting", items }} />);
    expect(screen.getByRole("status")).toHaveTextContent(heading);
    expect(screen.queryByRole("region")).toBeNull();
    // 実行・検証
    await userEvent.click(screen.getByRole("button", { name: "待っている作業を表示" }));
    expect(screen.getByRole("button", { name: "待っている作業を折りたたむ" })).toHaveAttribute("aria-expanded", "true");
    expect(within(screen.getByRole("region", { name: "待っている作業" })).getAllByRole("listitem").map((row) => row.textContent)).toEqual(rows);
    await userEvent.click(screen.getByRole("button", { name: "待っている作業を折りたたむ" }));
    expect(screen.queryByRole("region")).toBeNull();
  });

  // 待っている作業が無ければ何も描かない（正常系）
  test("session_status_banner_when_waiting: empty", () => {
    // 実行
    const { container } = render(<SessionStatusBanner status={{ kind: "waiting", items: [] }} />);
    // 検証
    expect(container).toBeEmptyDOMElement();
  });

  // 一覧の開閉を維持する条件（正常系）
  test.each<{ name: string; between: SessionStatus[]; open: number }>([
    { name: "items_changed", between: [], open: 1 },
    { name: "after_running", between: [{ kind: "running" }], open: 0 },
  ])("session_status_banner_when_items_changed: $name", async ({ between, open }) => {
    // 準備
    const { rerender } = render(<SessionStatusBanner status={{ kind: "waiting", items: [{ kind: "task", id: "t1", name: "調査", startedAt: "2026-12-29T11:14:00+00:00" }] }} />);
    await userEvent.click(screen.getByRole("button", { name: "待っている作業を表示" }));
    // 実行
    between.forEach((status) => { rerender(<SessionStatusBanner status={status} />); });
    rerender(<SessionStatusBanner status={{ kind: "waiting", items: [{ kind: "task", id: "t2", name: "テスト", startedAt: "2026-12-29T11:20:00+00:00" }] }} />);
    // 検証
    expect(screen.queryAllByRole("region")).toHaveLength(open);
  });

  // 作業の名前を文字のまま表示する（正常系）
  test("session_status_banner_when_name_has_markdown", async () => {
    // 準備
    const { container } = render(<SessionStatusBanner status={{ kind: "waiting", items: [{ kind: "task", id: "t1", name: "**強調** <b>x</b>", startedAt: "2026-12-29T11:14:00+00:00" }] }} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "待っている作業を表示" }));
    // 検証
    expect(screen.getByText("**強調** <b>x</b>")).toBeVisible();
    expect(container.querySelector("li strong, li b")).toBeNull();
  });

  // 状態を確認できないことを表示する（正常系）
  test("session_status_banner_when_unknown", () => {
    // 実行
    render(<SessionStatusBanner status={{ kind: "unknown" }} />);
    // 検証
    expect(screen.getByRole("status")).toHaveTextContent("セッションの状態を確認できません");
    expect(screen.getByRole("status")).toHaveTextContent("応答が止まった理由の記録がありません。新しいコメントを送信すると、取り込んでいないコメントと合わせて処理を依頼します。");
  });
});
