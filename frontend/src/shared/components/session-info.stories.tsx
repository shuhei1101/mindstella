// セッションの情報のストーリー
import type { Meta, StoryObj } from "@storybook/react-vite";
import { CircleEllipsis, CirclePause, CircleQuestionMark, CircleStop, Hourglass, Keyboard, LoaderCircle, PowerOff } from "lucide-react";
import { Fragment } from "react";
import { expect, screen, userEvent, waitFor, within } from "storybook/test";

import { ModalFrame } from "@/shared/components/modal-frame";
import { SessionInfo, type SessionInfoData } from "@/shared/components/session-info";
import { Topbar } from "@/shared/components/topbar";
import { useThemeStore } from "@/shared/stores/theme-store";

import classes from "./session-info.stories.module.css";

const NOW = new Date("2026-12-31T05:32:00+00:00");

const INFO: SessionInfoData = {
  context: { percent: 42, used: 420_000, limit: 1_000_000 },
  usage: { fiveHour: { percent: 24, resetsAt: "2026-12-31T09:00:00+00:00" }, weekly: { percent: 27, resetsAt: "2027-01-04T00:00:00+00:00" } },
  model: "Haiku 5.5",
  effort: "high",
  account: "account-a",
  workStartedAt: "2026-12-31T05:22:00+00:00",
  tmux: { name: "mindstella-tech-notes-8ad443", command: "tmux attach -t =mindstella-tech-notes-8ad443" },
};

/** 60 文字を超える、切れ目の無い値 */
const longOf = (head: string): string => `${head}-${"abcdefghij".repeat(7)}`;

const LONG_INFO: SessionInfoData = {
  ...INFO,
  context: { percent: 100, used: 1_000_000, limit: 1_000_000 },
  usage: { fiveHour: { percent: 100, resetsAt: "2026-12-31T09:00:00+00:00" }, weekly: { percent: 100, resetsAt: "2027-01-04T00:00:00+00:00" } },
  model: longOf("model"),
  account: longOf("account"),
  workStartedAt: "2026-12-26T02:01:00+00:00",
  tmux: { name: longOf("workspace"), command: `tmux -S /tmp/${longOf("socket")} attach -t =${longOf("workspace")}` },
};

const meta = {
  title: "Shared/SessionInfo",
  component: SessionInfo,
  args: { activity: "working", info: INFO, now: NOW },
  decorators: [
    // トップバーごと描くストーリーは、画面の幅いっぱいに描く
    (Story, { parameters }) => (
      <div className={parameters["layout"] === "fullscreen" ? undefined : classes.box}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof SessionInfo>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 作業中。7 種類の情報を全て取得できている */
export const Working: Story = {};

/** バックグラウンド待ち。今の作業の開始時刻を維持する */
export const Background: Story = { args: { activity: "background" } };

/** 待機。今の作業が無い */
export const Idle: Story = { args: { activity: "idle", info: { ...INFO, workStartedAt: null } } };

/** 停止。動作中のセッションが無く、tmux のコピーのボタンを出さない */
export const Stopped: Story = { args: { activity: "stopped", info: { ...INFO, context: null, model: null, effort: null, workStartedAt: null, tmux: null } } };

/** 利用枠を取得している間。バーの高さを保つ */
export const UsageLoading: Story = { args: { info: { ...INFO, usage: "loading" } } };

/** 利用枠を取得できない */
export const UsageUnavailable: Story = { args: { info: { ...INFO, usage: { fiveHour: null, weekly: null } } } };

/** 5 時間の利用枠のみを取得できない */
export const FiveHourUnavailable: Story = { args: { info: { ...INFO, usage: { fiveHour: null, weekly: { percent: 27, resetsAt: "2027-01-04T00:00:00+00:00" } } } } };

/** 起動した直後で、ステータスラインの入力が一度も届いていない。コンテキスト・モデル・エフォートのみを取得できない */
export const JustStarted: Story = { args: { activity: "idle", info: { ...INFO, context: null, model: null, effort: null, workStartedAt: null } } };

/** セッションを一度も作成していない。全ての値が無い（Empty） */
export const Empty: Story = { args: { activity: "stopped", info: { context: null, usage: { fiveHour: null, weekly: null }, model: null, effort: null, account: null, workStartedAt: null, tmux: null } } };

/** 値が長い。折り返して全文を出し、コピーのボタンを押し出さない */
export const LongText: Story = { args: { info: LONG_INFO } };

const TABS = [
  { key: "overview", label: "概要", icon: "home" },
  { key: "decisions", label: "検討事項", icon: "decision", count: 12 },
  { key: "docs", label: "資料", icon: "doc", count: 5 },
] as const;

/** トップバーのボタンが並ぶ画面でアイコンを押す台 */
const InTopbar = (props: Parameters<typeof SessionInfo>[0]) => (
  <>
    <Topbar title="要件出しのスキル mindmap を設計する" tabs={[...TABS]} current="decisions" theme="light" comments commentCount={3} pending pendingCount={5} filter onOpenHistory={() => undefined} onRefresh={() => undefined} onToggleSettings={() => undefined} session={props} />
    <main className={classes.page}>
      <h1>検討事項</h1>
      <p>D-12 プレビューの配置</p>
      <p>D-11 記録の保存先</p>
    </main>
  </>
);

const openInfo = async (canvasElement: HTMLElement): Promise<HTMLElement> => {
  await userEvent.click(within(canvasElement).getByRole("button", { name: /^セッションの状態/ }));
  return screen.findByRole("dialog", { name: "セッションの情報" });
};

const denyCopy = (): void => {
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: () => Promise.reject(new DOMException("denied", "NotAllowedError")) } });
};

const topbarStory = { parameters: { layout: "fullscreen" }, render: (args) => <InTopbar {...args} /> } satisfies Story;

/** トップバーのアイコン。押すと、今の画面に重ねて情報を開く */
export const Closed: Story = { ...topbarStory };

/** アイコンを押して開いた。Esc で閉じて、フォーカスをアイコンへ戻す */
export const Opened: Story = {
  ...topbarStory,
  play: async ({ canvasElement }) => {
    await openInfo(canvasElement);
    await userEvent.keyboard("{Escape}");
    await expect(screen.queryByRole("dialog", { name: "セッションの情報" })).toBeNull();
    await waitFor(async () => { await expect(within(canvasElement).getByRole("button", { name: /^セッションの状態/ })).toHaveFocus(); });
    await openInfo(canvasElement);
  },
};

/** ダークで開いた */
export const OpenedDark: Story = {
  ...topbarStory,
  beforeEach: () => {
    const before = useThemeStore.getState().theme;
    document.documentElement.dataset["theme"] = "dark";
    useThemeStore.setState({ theme: "dark" });
    return () => {
      document.documentElement.dataset["theme"] = before;
      useThemeStore.setState({ theme: before });
    };
  },
  play: async ({ canvasElement }) => { await openInfo(canvasElement); },
};

/** サーバーにつながらず、状態を取得できない間に開いた。取得済みの値を渡しても、どの値も「取得できません」にする */
export const OpenedUnknown: Story = {
  ...topbarStory,
  args: { activity: "unknown" },
  play: async ({ canvasElement }) => {
    const dialog = await openInfo(canvasElement);
    await expect(within(dialog).getAllByText("取得できません")).toHaveLength(8);
  },
};

/** 長い値で開いた */
export const OpenedLongText: Story = { ...topbarStory, args: { info: LONG_INFO }, play: async ({ canvasElement }) => { await openInfo(canvasElement); } };

/** コピーできない。入力欄を押しても情報は閉じず、Esc でコピーできないことの表示のみを閉じる */
export const CopyFailed: Story = {
  ...topbarStory,
  beforeEach: denyCopy,
  play: async ({ canvasElement }) => {
    const dialog = await openInfo(canvasElement);
    const copy = within(dialog).getByRole("button", { name: "tmux のコマンドをコピー" });
    await userEvent.click(copy);
    await userEvent.click(await within(dialog).findByRole("textbox", { name: "tmux のコマンドをコピー" }));
    await expect(dialog).toBeVisible();
    await userEvent.keyboard("{Escape}");
    await expect(within(dialog).queryByRole("textbox")).toBeNull();
    await expect(dialog).toBeVisible();
    await userEvent.click(copy);
    await within(dialog).findByRole("alert");
  },
};

/** 比較のための案 B。画面の中央にモーダルで重ねる */
export const OptionModal: Story = {
  ...topbarStory,
  render: (args) => (
    <>
      <InTopbar {...args} />
      <ModalFrame title="セッションの情報" closeLabel="セッションの情報を閉じる" onClose={() => undefined}>
        <div className={classes.modalBody}>
          <SessionInfo {...args} />
        </div>
      </ModalFrame>
    </>
  ),
};

/** 状態のアイコンの形状の案。A は今のモック */
const ICON_OPTIONS = [
  { name: "A", icons: [LoaderCircle, Hourglass, Keyboard, PowerOff, CircleQuestionMark] },
  { name: "B", icons: [LoaderCircle, CircleEllipsis, CirclePause, CircleStop, CircleQuestionMark] },
];

/** 比較のための、状態のアイコンの形状の案。トップバーと同じ背景と大きさで並べる */
export const OptionIcons: Story = {
  render: () => (
    <div className={classes.icons}>
      <span>案</span>
      {["作業中", "バックグラウンド待ち", "待機", "停止", "取得できない"].map((label) => <span key={label}>{label}</span>)}
      {ICON_OPTIONS.map(({ name, icons }) => (
        <Fragment key={name}>
          <span>{name}</span>
          {icons.map((Glyph, index) => <Glyph key={Glyph.displayName} size={16} strokeWidth={1.75} data-working={index === 0 || undefined} aria-hidden="true" />)}
        </Fragment>
      ))}
    </div>
  ),
};
