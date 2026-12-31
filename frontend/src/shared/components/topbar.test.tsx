import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { describe, expect, onTestFinished, test, vi } from "vitest";

import { Topbar } from "@/shared/components/topbar";
import { openerButton } from "@/shared/core/focus-targets";
import { watchFonts } from "@/shared/core/font-load";

vi.mock("@/shared/core/font-load", () => ({ watchFonts: vi.fn(() => () => undefined) }));

const TABS = [
  { key: "overview", label: "概要", icon: "home" },
  { key: "decisions", label: "検討事項", icon: "decision", count: 2 },
] as const;

describe("Topbar", () => {
  // タブを押すと onNavigate（正常系）
  test("topbar_when_navigate", async () => {
    // 準備
    const onNavigate = vi.fn();
    render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" onNavigate={onNavigate} />);
    // 実行
    await userEvent.click(screen.getByRole("link", { name: /検討事項/ }));
    // 検証
    expect(onNavigate).toHaveBeenCalledTimes(1);
    expect(onNavigate).toHaveBeenCalledWith("decisions");
  });

  // 差分の表示中は変更履歴のボタンに点だけを出し、差分の表示をやめるボタンを出さない（正常系）
  test("topbar_when_diff_point", () => {
    // 準備
    const { rerender } = render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" diffPoint={{ name: "V-2", sub: "10/04 13:05" }} onOpenHistory={vi.fn()} />);
    // 検証
    expect(screen.getByRole("button", { name: "変更履歴（過去の差分を表示中）" })).toBeInTheDocument();
    expect(screen.queryByText(/10\/04 13:05/)).toBeNull();
    expect(screen.queryByRole("button", { name: "差分の表示をやめる" })).toBeNull();
    // 差分を出していないとき
    rerender(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" diffPoint={null} onOpenHistory={vi.fn()} />);
    expect(screen.getByRole("button", { name: "変更履歴" })).toBeInTheDocument();
  });

  // 変更履歴のボタンに未読の件数を出す（正常系）
  test.each([
    { unread: 3, badge: "3", name: "変更履歴（未読 3 件）" },
    { unread: 120, badge: "99+", name: "変更履歴（未読 120 件）" },
    { unread: 0, badge: null, name: "変更履歴" },
  ])("topbar_when_history_unread ($unread)", ({ unread, badge, name }) => {
    // 実行
    render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" diffPoint={null} historyUnread={unread} onOpenHistory={vi.fn()} />);
    // 検証
    const button = screen.getByRole("button", { name });
    if (badge === null) expect(button.textContent).not.toMatch(/\d/);
    else expect(button).toHaveTextContent(badge);
  });

  // marked のタブに点を重ねる（正常系）
  test("topbar_when_tab_marked", () => {
    // 準備
    const tabs = [TABS[0], { ...TABS[1], marked: true }];
    // 実行
    render(<Topbar title="話し合い" tabs={tabs} current="overview" theme="light" />);
    // 検証
    expect(screen.getByRole("link", { name: /検討事項/ })).toHaveTextContent("新規・変更・削除した項目があります");
    expect(screen.getByRole("link", { name: /概要/ })).not.toHaveTextContent("新規・変更・削除した項目があります");
  });

  // offline で接続の状態を出す（正常系）
  test("topbar_when_offline", () => {
    // 実行
    render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" connection="offline" readAt="2026-10-04T02:21:00+00:00" />);
    // 検証
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("サーバーにつながりません（10/04 11:21 に読んだ記録）");
    expect(status).not.toHaveAttribute("title");
  });

  // 100 件以上は 99+（正常系）
  test("topbar_when_many_comments", () => {
    // 実行
    render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" comments commentCount={120} />);
    // 検証
    const button = screen.getByRole("button", { name: /120/ });
    expect(button).toHaveTextContent("99+");
  });

  // 音声入力中の表示と通知のバー（正常系）
  test("topbar_when_voice", async () => {
    // 準備
    const onOpenVoice = vi.fn();
    const onDismissVoiceNotice = vi.fn();
    const { rerender } = render(
      <Topbar
        title="話し合い"
        tabs={[...TABS]}
        current="overview"
        theme="light"
        comments
        voice={{ state: "recording", label: "D-022 へのコメント", elapsed: 12 }}
        onOpenVoice={onOpenVoice}
        onDismissVoiceNotice={onDismissVoiceNotice}
      />,
    );
    // 実行
    const voice = screen.getByRole("button", { name: "音声入力中（D-022 へのコメント）。録音中の入力欄へ移動" });
    await userEvent.click(voice);
    // 検証
    expect(voice).toHaveTextContent("0:12");
    expect(voice.compareDocumentPosition(screen.getByRole("button", { name: /コメント（/ })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(onOpenVoice).toHaveBeenCalledTimes(1);
    rerender(
      <Topbar
        title="話し合い"
        tabs={[...TABS]}
        current="overview"
        theme="light"
        comments
        voice={{ state: "transcribing", label: "D-022 へのコメント", elapsed: 0 }}
        onOpenVoice={onOpenVoice}
        onDismissVoiceNotice={onDismissVoiceNotice}
      />,
    );
    expect(screen.getByRole("button", { name: "文字起こし中（D-022 へのコメント）。入力欄へ移動" })).not.toHaveTextContent("文字起こし中");
    rerender(
      <Topbar
        title="話し合い"
        tabs={[...TABS]}
        current="overview"
        theme="light"
        comments
        voice={{ state: "paused", label: "D-022 へのコメント", elapsed: 12 }}
        onOpenVoice={onOpenVoice}
        onDismissVoiceNotice={onDismissVoiceNotice}
      />,
    );
    const paused = screen.getByRole("button", { name: "一時停止中（D-022 へのコメント）。録音中の入力欄へ移動" });
    expect(paused).toHaveTextContent("0:12");
    expect(paused).not.toHaveClass("border-topbar-danger");
    rerender(
      <Topbar
        title="話し合い"
        tabs={[...TABS]}
        current="overview"
        theme="light"
        comments
        voiceNotice={{ kind: "failed", text: "D-022 へのコメントを送信できませんでした。文字起こしの結果は入力欄に残しています。" }}
        onOpenVoice={onOpenVoice}
        onDismissVoiceNotice={onDismissVoiceNotice}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("D-022 へのコメントを送信できませんでした。");
    await userEvent.click(screen.getByRole("button", { name: "入力欄を開く" }));
    await userEvent.click(screen.getByRole("button", { name: "閉じる" }));
    expect(onOpenVoice).toHaveBeenCalledTimes(2);
    expect(onDismissVoiceNotice).toHaveBeenCalledTimes(1);
  });

  // 更新のボタンを押すと onRefresh、保留中は点と「更新があります」（正常系）
  test("topbar_when_refresh", async () => {
    // 準備
    const onRefresh = vi.fn();
    const { rerender } = render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" onRefresh={onRefresh} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "最新の記録を読み込む" }));
    // 検証
    expect(onRefresh).toHaveBeenCalledTimes(1);
    rerender(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" onRefresh={onRefresh} stale />);
    expect(screen.getByRole("button", { name: "更新があります。最新の記録を読み込む" })).toBeInTheDocument();
    rerender(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" onRefresh={onRefresh} refreshing />);
    const busy = screen.getByRole("button", { name: "最新の記録を読み込む" });
    expect(busy).toHaveAttribute("aria-busy", "true");
    expect(busy).toBeDisabled();
    rerender(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" />);
    expect(screen.queryByRole("button", { name: /最新の記録を読み込む/ })).toBeNull();
  });

  // ボタンは名前を文字で出さず、ツールチップと読み上げに持つ（正常系）
  test("topbar_when_icon_only", () => {
    // 準備
    const { container } = render(
      <Topbar
        title="話し合い"
        tabs={[...TABS]}
        current="decisions"
        theme="light"
        comments
        commentCount={3}
        filter
        onToggleFilter={vi.fn()}
        pending
        pendingCount={4}
        onTogglePending={vi.fn()}
        onToggleSettings={vi.fn()}
      />,
    );
    // 検証
    for (const name of ["表示の設定", "絞り込み", "保存待ち（4 件）", "コメント（レビュー中 3 件）"]) {
      const label = name.replace(/（.*/, "");
      const button = screen.getByRole("button", { name });
      expect(button).not.toHaveTextContent(label);
      expect(button).toHaveAttribute("data-tooltip", label);
    }
    // 話し合いの題名の全文（部品設計の引数 title）を除き、状態の表示とボタンは title 属性を持たない
    expect(container.querySelectorAll("button[title], [role='status'][title], button [title]")).toHaveLength(0);
  });

  // 重なった ID の通知を出す（正常系）
  test("topbar_when_duplicate_ids", () => {
    // 実行
    render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" duplicateIds={[{ id: "D-12", kind: "検討事項" }]} />);
    // 検証
    expect(screen.getByRole("alert")).toHaveTextContent("同じ ID の項目が 2 件あります");
    expect(screen.getByRole("link", { name: "D-12" })).toBeInTheDocument();
  });
  // 再起動の失敗をタブのバーの下に出し、再起動を伝える（正常系）
  test("topbar_when_session_failed", async () => {
    // 準備
    const onRestartSession = vi.fn();
    const { rerender } = render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" duplicateIds={[{ id: "D-12", kind: "検討事項" }]} sessionStatus={{ kind: "failed", reason: "空いたアカウントがありません。", retrying: false }} onRestartSession={onRestartSession} />);
    const bar = screen.getByText("MindStella のセッションを再起動できませんでした");
    const notice = screen.getByText(/同じ ID の項目が 2 件あります/);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "再起動" }));
    // 検証
    expect(screen.getByRole("navigation", { name: "項目の種類" }).compareDocumentPosition(bar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(bar.compareDocumentPosition(notice) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(onRestartSession).toHaveBeenCalledTimes(1);
    rerender(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" sessionStatus={{ kind: "running" }} onRestartSession={onRestartSession} />);
    expect(screen.queryByText("MindStella のセッションを再起動できませんでした")).toBeNull();
  });
  // クローズの状態のバーを出し、開き直しを伝える（正常系）
  test("topbar_when_session_closed", async () => {
    // 準備
    const onReopenWorkspace = vi.fn();
    render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" sessionStatus={{ kind: "closed", reopening: false, error: null }} onReopenWorkspace={onReopenWorkspace} />);
    const bar = screen.getByText("クローズしています");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "開き直す" }));
    // 検証
    expect(screen.getByRole("navigation", { name: "項目の種類" }).compareDocumentPosition(bar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(onReopenWorkspace).toHaveBeenCalledTimes(1);
  });
  // 残っている録音の帯の種類ごとのボタンとイベント（正常系）
  test("topbar_when_voice_notice_restored", async () => {
    // 準備
    const onOpenVoice = vi.fn();
    const onDismissVoiceNotice = vi.fn();
    const onTranscribeVoiceNotice = vi.fn();
    const onDiscardVoiceNotice = vi.fn();
    const onCopyVoiceNotice = vi.fn();
    const handlers = { onOpenVoice, onDismissVoiceNotice, onTranscribeVoiceNotice, onDiscardVoiceNotice, onCopyVoiceNotice };
    const renderNotice = (voiceNotice: ComponentProps<typeof Topbar>["voiceNotice"]) => <Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" voiceNotice={voiceNotice} {...handlers} />;
    // 実行・検証: restorable
    const { rerender } = render(renderNotice({ kind: "restorable", text: "D-022 へのコメントの録音（0:42）が残っています。" }));
    expect(screen.getByRole("button", { name: "入力欄を開く" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "閉じる" })).toBeNull();
    // 実行・検証: orphan の「文字起こし」
    rerender(renderNotice({ kind: "orphan", text: "D-022 が無くなったため" }));
    await userEvent.click(screen.getByRole("button", { name: "文字起こし" }));
    expect(onTranscribeVoiceNotice).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "閉じる" })).toBeNull();
    // 実行・検証: orphan の「破棄」→「録音を破棄」
    await userEvent.click(screen.getByRole("button", { name: "破棄" }));
    const dialog = await screen.findByRole("dialog", { name: "残っている録音を破棄しますか" });
    await userEvent.click(within(dialog).getByRole("button", { name: "録音を破棄" }));
    expect(onDiscardVoiceNotice).toHaveBeenCalledTimes(1);
    // 実行・検証: orphan-transcribing
    rerender(renderNotice({ kind: "orphan-transcribing", text: "文字起こししています。" }));
    expect(screen.getByRole("button", { name: "破棄" })).toBeDisabled();
    const busy = screen.getByRole("button", { name: "文字起こし中" });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute("aria-busy", "true");
    // 実行・検証: orphan-result のコピー
    rerender(renderNotice({ kind: "orphan-result", text: "残っていた録音を文字起こししました。", result: "案 A にする" }));
    await userEvent.click(screen.getByRole("button", { name: "文字起こしの結果をコピー" }));
    expect(onCopyVoiceNotice).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "閉じる" })).toBeInTheDocument();
    // 実行・検証: not-saved
    rerender(renderNotice({ kind: "not-saved", text: "この端末に録音を残せないため、ページが読み込み直されると録音が失われます。" }));
    expect(screen.getByRole("button", { name: "閉じる" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "入力欄を開く" })).toBeNull();
    expect(screen.queryByRole("button", { name: "文字起こし" })).toBeNull();
    expect(screen.queryByRole("button", { name: "破棄" })).toBeNull();
  });

  // 録音中の再生と録音の途切れの通知のバーのボタンとイベント（正常系）
  test.each(["playback-blocked", "stalled"] as const)("topbar_when_voice_notice_blocked (%s)", async (kind) => {
    // 準備
    const onOpenVoice = vi.fn();
    const onDismissVoiceNotice = vi.fn();
    render(<Topbar title="話し合い" tabs={[...TABS]} current="overview" theme="light" voiceNotice={{ kind, text: "通知の文" }} onOpenVoice={onOpenVoice} onDismissVoiceNotice={onDismissVoiceNotice} />);
    // 実行・検証
    if (kind === "playback-blocked") {
      expect(screen.queryByRole("button", { name: "入力欄を開く" })).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "閉じる" }));
      expect(onDismissVoiceNotice).toHaveBeenCalledTimes(1);
      return;
    }
    expect(screen.queryByRole("button", { name: "閉じる" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "入力欄を開く" }));
    expect(onOpenVoice).toHaveBeenCalledTimes(1);
  });

  // 「CLAUDE.md」のタブに、保存待ちのマーカーを出す（正常系）
  test.each([
    { name: "pending", pending: "pending" as const, mark: "保存待ち" },
    { name: "blocked", pending: "blocked" as const, mark: "書き込めない" },
    { name: "none", pending: null, mark: null },
  ])("topbar_when_claude_md_pending ($name)", ({ pending, mark }) => {
    // 実行
    render(<Topbar title="話し合い" tabs={[...TABS, { key: "claude-md", label: "CLAUDE.md", icon: "rule", count: 4, pending }]} current="overview" theme="light" />);
    // 検証
    const tab = screen.getByRole("link", { name: /CLAUDE\.md/ });
    expect(tab.dataset["tab"]).toBe("claude-md");
    expect(tab.querySelector<HTMLElement>("[data-kind]")?.dataset["kind"] ?? null).toBe(pending);
    expect(["保存待ち", "書き込めない"].find((text) => tab.textContent.includes(text)) ?? null).toBe(mark);
  });

  // 開いている画面のタブがバーの外にあれば、バーの中のみをスクロールして見える位置へ移す（正常系）
  test("topbar_when_tab_scrolled", () => {
    // 準備
    const keys = ["overview", "decisions", "tasks", "research", "docs", "external", "claude-md", "terms", "notes", "logs"] as const;
    const tabs = keys.map((key) => ({ key, label: key === "logs" ? "会話ログ" : key, icon: "home" as const }));
    const offsetLeft = vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockImplementation(function (this: HTMLElement) {
      return keys.indexOf(this.getAttribute("data-tab") as (typeof keys)[number]) * 100;
    });
    const offsetWidth = vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(100);
    const clientWidth = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
    const scrollY = window.scrollY;
    // 実行
    render(<Topbar title="話し合い" tabs={tabs} current="logs" theme="light" />);
    // 検証
    expect(screen.getByRole("navigation", { name: "項目の種類" }).scrollLeft).toBe(700);
    expect(window.scrollY).toBe(scrollY);
    offsetLeft.mockRestore();
    offsetWidth.mockRestore();
    clientWidth.mockRestore();
  });
});

describe("Topbar fonts", () => {
  // 書体の適用でタブの幅が変わったら、開いている画面のタブを見える位置へ移し直す（正常系）
  test("topbar_when_fonts_applied", () => {
    // 準備
    const keys = ["overview", "decisions", "tasks", "logs"] as const;
    const tabs = keys.map((key) => ({ key, label: key, icon: "home" as const }));
    let width = 50;
    vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockImplementation(function (this: HTMLElement) {
      return keys.indexOf(this.getAttribute("data-tab") as (typeof keys)[number]) * width;
    });
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(() => width);
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
    onTestFinished(() => { vi.restoreAllMocks(); });
    vi.mocked(watchFonts).mockClear();
    render(<Topbar title="話し合い" tabs={tabs} current="logs" theme="light" />);
    const bar = screen.getByRole("navigation", { name: "項目の種類" });
    const before = bar.scrollLeft;
    // 実行
    width = 100;
    act(() => { vi.mocked(watchFonts).mock.calls.at(-1)?.[0](); });
    // 検証
    expect([before, bar.scrollLeft]).toEqual([0, 100]);
  });
});

describe("Topbar opener", () => {
  // パネルとドロワーを開くボタンに、フォーカスの移動先の属性を付ける（正常系）
  test.each([
    { name: "comments" as const, label: "コメント（レビュー中 0 件）" },
    { name: "pending" as const, label: "保存待ち（1 件）" },
    { name: "display" as const, label: "表示の設定" },
    { name: "filter" as const, label: "絞り込み" },
  ])("topbar_when_opener ($name)", ({ name, label }) => {
    // 実行
    render(<Topbar title="話し合い" tabs={[...TABS]} current="decisions" theme="light" comments pending pendingCount={1} filter onToggleSettings={vi.fn()} />);
    // 検証
    expect(openerButton(name)).toBe(screen.getByRole("button", { name: label }));
  });
});
