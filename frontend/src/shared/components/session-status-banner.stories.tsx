// MindStella のセッションの状態のバーのストーリー（状態ごと）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, userEvent, within } from "storybook/test";

import { SessionStatusBanner, type WaitingItem } from "@/shared/components/session-status-banner";
import { openBandText } from "@/testing/story-actions";

/** 再起動に失敗した理由（claude-balancer の標準エラー） */
const REASON = "空いたアカウントがありません（claude-balancer: all accounts are at the usage limit）。";

const meta = {
  title: "Shared/SessionStatusBanner",
  component: SessionStatusBanner,
  args: { status: { kind: "restarting", waiting: 0 }, onRestart: fn(), onClose: fn() },
} satisfies Meta<typeof SessionStatusBanner>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 再起動の途中。回るマーカーと「MindStella のセッションを再起動しています」。送信したコメントは準備ができてから入力する */
export const Restarting: Story = {};

/** 再起動の途中にコメントを 2 件送信した。入力を待っている件数を出す */
export const RestartingWithWaiting: Story = { args: { status: { kind: "restarting", waiting: 2 } } };

/** 再起動に失敗した。理由（`last_error`）と「再起動」のボタンを出す */
export const Failed: Story = { args: { status: { kind: "failed", reason: REASON, retrying: false } } };

/** 「再起動」を押してから起動中に戻るまで。ボタンを押せなくし、回るマーカーと「再起動中」 */
export const Retrying: Story = { args: { status: { kind: "failed", reason: REASON, retrying: true } } };

/** 追加の MCP とプラグインの記録が無い警告（`launch_record_missing`）。閉じるボタンで閉じる */
export const LaunchRecordMissing: Story = { args: { status: { kind: "launch_record_missing" } } };

/** 起動中。何も出さない */
export const Running: Story = { args: { status: { kind: "running" } } };

/** 長い理由。パスや標準エラーの切れ目の無い文字を折り返し、「再起動」のボタンを押し出さない */
export const LongText: Story = {
  args: {
    status: {
      kind: "failed",
      reason:
        "追加のプラグインのフォルダ /home/user/.local/state/mindstella/workspaces/very-long-workspace-name-0123456789abcdef/plugins/mindstella-extra-plugin-with-a-very-long-name/.claude-plugin/plugin.json を読めませんでした。claude-balancer の標準エラー: lease-rejected:account-a(5h=98%),account-b(5h=97%),account-c(weekly=100%),exit-code=-125",
      retrying: false,
    },
  },
};

/** 理由が空。見出しと「再起動」のボタンだけを出す */
export const Empty: Story = { args: { status: { kind: "failed", reason: "", retrying: false } } };

/** 幅 390px。見出しと本文を 1 行に折りたたみ、開閉のボタンと「再起動」のボタンを右に残す */
export const Narrow: Story = {
  args: { status: { kind: "failed", reason: REASON, retrying: false } },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 幅 390px で本文の全文を開いた。見出しと本文を折り返し、開閉のボタンで 1 行に戻す */
export const NarrowExpanded: Story = {
  ...Narrow,
  play: ({ canvasElement }) => openBandText(canvasElement),
};

/** 開き直しに失敗した理由（project-index の標準エラー） */
const REOPEN_ERROR = "project-index が配信元の行を変更できませんでした（project-index: connection refused 127.0.0.1:8770）。";

/** ワークスペースがクローズしている。錠のマーカーと「クローズしています」と「開き直す」のボタンを出す */
export const Closed: Story = { args: { status: { kind: "closed", reopening: false, error: null } } };

/** 「開き直す」を押してから応答までの間。ボタンを押せなくし、回るマーカーと「開き直し中」。続けて押しても依頼は 1 件だけ */
export const Reopening: Story = { args: { status: { kind: "closed", reopening: true, error: null } } };

/** 開き直しに失敗した。理由と「ワークスペースはクローズしたままです。」を出し、「開き直す」のボタンを残す */
export const ReopenFailed: Story = { args: { status: { kind: "closed", reopening: false, error: REOPEN_ERROR } } };

/** 幅 390px でクローズしている。見出しと本文を 1 行に折りたたみ、開閉のボタンと「開き直す」のボタンを右に残す */
export const ClosedNarrow: Story = { ...Narrow, args: { status: { kind: "closed", reopening: false, error: null } } };

/** 幅 390px で開き直しに失敗した。理由を 1 行に折りたたみ、「開き直す」のボタンを押し出さない */
export const ReopenFailedNarrow: Story = { ...Narrow, args: { status: { kind: "closed", reopening: false, error: REOPEN_ERROR } } };

/** 待っているバックグラウンドタスク 2 件と予約 1 件 */
const WAITING_ITEMS: WaitingItem[] = [
  { kind: "task", id: "a1", name: "設計書の影響範囲を調べる", startedAt: "2026-12-29T11:14:00+00:00" },
  { kind: "task", id: "b2", name: "uv run pytest tests/integration -v", startedAt: "2026-12-29T11:20:00+00:00" },
  { kind: "cron", id: "c3", name: "CI の結果を確認する", nextAt: "2026-12-29T11:45:00+00:00", schedule: "*/15 * * * *" },
];

/** 切れ目の無い文字を含む、上限の 1000 文字の予約の名前 */
const LONG_NAME = `/home/user/.local/state/mindstella/workspaces/${"0123456789abcdef".repeat(12)} の記録を確認し、${"未完了の作業があれば続きを進める。".repeat(60)}`.slice(0, 1000);

/** 待っている作業を件数の分だけ作る */
const manyItems = (count: number): WaitingItem[] => Array.from({ length: count }, (_, index) => ({ kind: "task", id: `t${String(index)}`, name: `調査 ${String(index + 1)}: 候補のライブラリを比較する`, startedAt: "2026-12-29T11:14:00+00:00" }));

/** 待っている作業の一覧を開く */
const openWaiting = async (canvasElement: HTMLElement): Promise<void> => {
  const canvas = within(canvasElement);
  await userEvent.click(canvas.getByRole("button", { name: "待っている作業を表示" }));
  await expect(canvas.getByRole("region", { name: "待っている作業" })).toBeVisible();
};

/** バックグラウンド待ち。見出しに件数を出し、一覧は閉じている */
export const Waiting: Story = { args: { status: { kind: "waiting", items: WAITING_ITEMS } } };

/** 一覧を開いた。バックグラウンドタスクは名前と開始時刻、予約は名前と次の実行予定を出す */
export const WaitingExpanded: Story = { ...Waiting, play: ({ canvasElement }) => openWaiting(canvasElement) };

/** 次の実行予定が分からない予約のみ。予約の間隔を出す */
export const WaitingCronOnly: Story = {
  args: { status: { kind: "waiting", items: [{ kind: "cron", id: "c3", name: "CI の結果を確認する", nextAt: null, schedule: "*/15 * * * *" }] } },
  play: ({ canvasElement }) => openWaiting(canvasElement),
};

/** 名前が 1000 文字。折り返し、一覧の中でスクロールする */
export const WaitingLongText: Story = {
  args: { status: { kind: "waiting", items: [{ kind: "cron", id: "c3", name: LONG_NAME, nextAt: "2026-12-29T11:45:00+00:00", schedule: "*/15 * * * *" }, ...WAITING_ITEMS.slice(0, 2)] } },
  play: ({ canvasElement }) => openWaiting(canvasElement),
};

/** 500 件。一覧の中でスクロールし、本文を押し下げる高さを一定に保つ */
export const WaitingMany: Story = { args: { status: { kind: "waiting", items: manyItems(500) } }, play: ({ canvasElement }) => openWaiting(canvasElement) };

/** 501 件。500 件のときと同じ高さで、一覧の中でスクロールする */
export const WaitingOverLimit: Story = { args: { status: { kind: "waiting", items: manyItems(501) } }, play: ({ canvasElement }) => openWaiting(canvasElement) };

/** 待っている作業が 0 件。何も出さない */
export const WaitingEmpty: Story = { args: { status: { kind: "waiting", items: [] } } };

/** 応答が止まった理由を特定できない。状態を確認できないことと、新しいコメントの送信で処理を再開できることを出す */
export const Unknown: Story = { args: { status: { kind: "unknown" } } };

/** 幅 390px で一覧を開いた。時刻を名前の下に出し、開閉のボタンを右に残す */
export const WaitingNarrow: Story = { ...Narrow, args: { status: { kind: "waiting", items: WAITING_ITEMS } }, play: ({ canvasElement }) => openWaiting(canvasElement) };

/** 幅 390px で状態を確認できない。見出しと本文を 1 行に折りたたみ、開閉のボタンを右に残す */
export const UnknownNarrow: Story = { ...Narrow, args: { status: { kind: "unknown" } } };
