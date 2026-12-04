// MindStella のセッションの状態のバーのストーリー（状態ごと）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, userEvent, within } from "storybook/test";

import { SessionStatusBanner } from "@/shared/components/session-status-banner";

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
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getByRole("button", { name: "通知の全文を表示" }));
    await expect(within(canvasElement).getByRole("button", { name: "通知を折りたたむ" })).toHaveAttribute("aria-expanded", "true");
  },
};

/** 開き直しに失敗した理由（project-index の標準エラー） */
const REOPEN_ERROR = "project-index が配信元の行を変更できませんでした（project-index: connection refused 127.0.0.1:8770）。";

/** ワークスペースがクローズしている。錠のマーカーと「このワークスペースはクローズしています」と「開き直す」のボタンを出す */
export const Closed: Story = { args: { status: { kind: "closed", reopening: false, error: null } } };

/** 「開き直す」を押してから応答までの間。ボタンを押せなくし、回るマーカーと「開き直し中」。続けて押しても依頼は 1 件だけ */
export const Reopening: Story = { args: { status: { kind: "closed", reopening: true, error: null } } };

/** 開き直しに失敗した。理由と「ワークスペースはクローズしたままです。」を出し、「開き直す」のボタンを残す */
export const ReopenFailed: Story = { args: { status: { kind: "closed", reopening: false, error: REOPEN_ERROR } } };

/** 幅 390px でクローズしている。見出しと本文を 1 行に折りたたみ、開閉のボタンと「開き直す」のボタンを右に残す */
export const ClosedNarrow: Story = { ...Narrow, args: { status: { kind: "closed", reopening: false, error: null } } };

/** 幅 390px で開き直しに失敗した。理由を 1 行に折りたたみ、「開き直す」のボタンを押し出さない */
export const ReopenFailedNarrow: Story = { ...Narrow, args: { status: { kind: "closed", reopening: false, error: REOPEN_ERROR } } };
