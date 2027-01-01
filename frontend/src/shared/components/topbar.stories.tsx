// トップバーのストーリー（部品設計『トップバー.tsx』の状態）

import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, screen, userEvent, within } from "storybook/test";

import { Topbar, type TopbarProps, type TopbarTab } from "@/shared/components/topbar";
import { useThemeStore } from "@/shared/stores/theme-store";
import { openBandText } from "@/testing/story-actions";

const TABS: TopbarTab[] = [
  { key: "overview", label: "概要", icon: "home" },
  { key: "decisions", label: "検討事項", icon: "decision", count: 12 },
  { key: "docs", label: "資料", icon: "doc", count: 5 },
  { key: "external", label: "外部", icon: "link", count: 2 },
  { key: "claude-md", label: "CLAUDE.md", icon: "rule", count: 6 },
  { key: "tasks", label: "タスク", icon: "task", count: 8 },
  { key: "research", label: "調査", icon: "research", count: 3 },
  { key: "terms", label: "用語集", icon: "term", count: 9 },
  { key: "notes", label: "メモ", icon: "note", count: 4 },
  { key: "logs", label: "会話ログ", icon: "log", count: 20 },
];

const meta = {
  title: "Shared/Topbar",
  component: Topbar,
  // ダークのときは、画面全体の色の組も切り替える（Mantine の配色はテーマの状態に従うため、保存領域を書き換えずに状態ごと切り替える）
  beforeEach: ({ args }) => {
    const before = useThemeStore.getState().theme;
    document.documentElement.dataset["theme"] = args.theme;
    useThemeStore.setState({ theme: args.theme });
    return () => {
      document.documentElement.dataset["theme"] = before;
      useThemeStore.setState({ theme: before });
    };
  },
  args: {
    title: "要件出しのスキル mindmap を設計する",
    tabs: TABS,
    current: "overview",
    theme: "light",
    onNavigate: fn(),
    onOpenSearch: fn(),
    onThemeChange: fn(),
    onToggleSettings: fn(),
  },
} satisfies Meta<TopbarProps>;

export default meta;

type Story = StoryObj<TopbarProps>;

/** 概要を開いている。開いている画面のタブにマーカーの色の下線 */
export const Overview: Story = { args: { current: "overview" } };

/** 題名が長い。1 行で末尾を省略し、検索の起点とテーマの切り替えを押し出さない */
export const LongTitle: Story = {
  args: {
    title:
      "プレビューの画面（概要・検討事項・タスク・資料・詳細パネル）を見本に沿って作るための話し合いの記録",
  },
};

/** ダーク */
export const Dark: Story = { args: { theme: "dark" } };

/** 幅 390px。検索の起点を虫眼鏡だけにし、題名を隠す。タブはバーの中で横にスクロールする */
export const Narrow: Story = {
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 「外部」タブを開いている。資料の右の「外部」タブに外部の資料の件数を出す */
export const External: Story = { args: { current: "external" } };

const NARROW = {
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 幅 390px で、バーの右側にある「会話ログ」を開いている。バーの中を横にスクロールして、開いている画面のタブを見える位置に出す */
export const TabsScrolledToCurrent: Story = {
  ...NARROW,
  args: { current: "logs" },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const tab = canvas.getByRole("link", { name: /会話ログ/ });
    await expect(tab).toHaveAttribute("aria-current", "page");
    const bar = canvas.getByRole("navigation", { name: "項目の種類" });
    const barBox = bar.getBoundingClientRect();
    const tabBox = tab.getBoundingClientRect();
    await expect(tabBox.right).toBeLessThanOrEqual(barBox.right + 1);
    await expect(tabBox.left).toBeGreaterThanOrEqual(barBox.left - 1);
  },
};

/** サーバーにつながらない。検索の起点の左にマーカーだけを出し、「サーバーにつながりません（{日時} に読み込んだ記録）」をツールチップと読み上げに持つ */
export const Offline: Story = {
  args: { connection: "offline", readAt: "2026-10-04T02:21:00+00:00" },
  parameters: {
    viewport: {
      options: { wide: { name: "幅 1280px", styles: { width: "1280px", height: "900px" } } },
    },
  },
  globals: { viewport: { value: "wide", isRotated: false } },
};

/** 幅 390px でサーバーにつながらない。`Offline` と同じくマーカーだけを出し、状態と読み込んだ日時をツールチップと読み上げに持つ */
export const OfflineNarrow: Story = {
  args: { connection: "offline", readAt: "2026-10-04T02:21:00+00:00" },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 変更履歴でまとまりを選んだ間。「変更履歴」のボタンの左上にオレンジの点を付け、差分の表示をやめる × は配置しない。変わった項目を持つ検討事項・資料のタブに点 */
export const DiffOn: Story = {
  args: {
    diffPoint: { name: "フェーズの切り方を見直しに戻す", sub: "10/04 14:45" },
    historyUnread: 1,
    onOpenHistory: fn(),
    tabs: [
      { key: "overview", label: "概要", icon: "home" },
      { key: "decisions", label: "検討事項", icon: "decision", count: 12, marked: true },
      { key: "tasks", label: "タスク", icon: "task", count: 8 },
      { key: "research", label: "調査", icon: "research", count: 3 },
      { key: "docs", label: "資料", icon: "doc", count: 5, marked: true },
      { key: "terms", label: "用語集", icon: "term", count: 9 },
      { key: "notes", label: "メモ", icon: "note", count: 4 },
      { key: "logs", label: "会話ログ", icon: "log", count: 20 },
    ],
  },
};

/** 差分を出していない間に、未読のまとまりが 3 件ある。「変更履歴」のボタンの右上に件数を出す */
export const HistoryUnread: Story = { args: { onOpenHistory: fn(), historyUnread: 3 } };

/** 未読のまとまりが 100 件以上。件数を「99+」にする */
export const HistoryUnreadMany: Story = { args: { onOpenHistory: fn(), historyUnread: 120 } };

/** 幅 390px のサーバーの配信で、差分の表示の間。「変更履歴」とコメントのボタンをアイコン（件数つき）だけにし、点と未読の件数の付いた「変更履歴」のボタンを押し出さずに収める */
export const DiffOnNarrow: Story = {
  args: {
    diffPoint: { name: "フェーズの切り方を見直しに戻す", sub: "10/04 14:45" },
    historyUnread: 12,
    onOpenHistory: fn(),
    comments: true,
    commentCount: 3,
  },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** コメントのボタンを右端に配置し、全体の検索の起点を中央へ配置する。件数を塗りで出す */
export const Comments: Story = { args: { comments: true, commentCount: 3 } };

/** レビュー中のコメントが 0 件。押せるまま、件数の塗りを削除して目立たせない */
export const CommentsZero: Story = { args: { comments: true, commentCount: 0 } };

/** 100 件以上。件数を 99+ にし、読み上げの名前には実際の件数を持つ */
export const CommentsMany: Story = { args: { comments: true, commentCount: 120 } };

/** コメントの一覧を開いている。ボタンを枠と面で選んだ見た目にする */
export const CommentsOpen: Story = { args: { comments: true, commentCount: 3, commentsOpen: true } };

/** 幅 390px。コメントのボタンの文字を隠し、マーカーと件数だけにする */
export const CommentsNarrow: Story = {
  args: { comments: true, commentCount: 3 },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** オープンのスレッドに未読がある。吹き出しのマーカーの右上に点を重ね、レビュー中の件数はそのまま出す。ボタンの幅は `Comments` と同じ */
export const CommentsUnread: Story = { args: { comments: true, commentCount: 3, commentsUnread: true } };

/** 未読があり、レビュー中は 0 件。点を出し、件数は塗りを削除した 0 のまま */
export const CommentsUnreadZero: Story = { args: { comments: true, commentCount: 0, commentsUnread: true } };

/** 未読があり、コメントの一覧を開いている。選んだ見た目の枠線と面に点を重ねる */
export const CommentsUnreadOpen: Story = { args: { comments: true, commentCount: 3, commentsUnread: true, commentsOpen: true } };

/** 幅 390px で未読がある。コメントのボタンはマーカーと件数だけで、点を重ねてもボタンと × を押し出さず 390px の中に収める */
export const CommentsUnreadNarrow: Story = {
  args: { comments: true, commentCount: 3, commentsUnread: true },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 表示の設定のパネルを開いている。表示の設定のボタンを枠と面で選んだ見た目にし、コメントのボタンは選んでいない見た目のまま */
export const SettingsOpen: Story = { args: { comments: true, commentCount: 3, settingsOpen: true } };

/** 「CLAUDE.md」タブに保存待ちの編集がある。差分の点と形と位置で見分けられるマーカーを、件数の後ろに出す */
export const ClaudeMdPending: Story = { args: { current: "claude-md", tabs: TABS.map((tab) => (tab.key === "claude-md" ? { ...tab, pending: "pending" as const } : { ...tab, marked: tab.key === "decisions" })) } };

/** 「CLAUDE.md」タブに書き込めない編集がある */
export const ClaudeMdBlocked: Story = { args: { tabs: TABS.map((tab) => (tab.key === "claude-md" ? { ...tab, pending: "blocked" as const } : tab)) } };

/** 幅 390px で「CLAUDE.md」タブに保存待ちの編集がある。開いているタブを見える位置へ寄せる */
export const ClaudeMdPendingNarrow: Story = {
  args: { ...ClaudeMdPending.args },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 表示の設定でタスクと資料を除外した。タブのバーからその 2 つを除外し、概要は残す */
export const KindsHidden: Story = {
  args: {
    comments: true,
    commentCount: 3,
    tabs: [
      { key: "overview", label: "概要", icon: "home" },
      { key: "decisions", label: "検討事項", icon: "decision", count: 12 },
      { key: "research", label: "調査", icon: "research", count: 3 },
      { key: "terms", label: "用語集", icon: "term", count: 9 },
      { key: "notes", label: "メモ", icon: "note", count: 4 },
      { key: "logs", label: "会話ログ", icon: "log", count: 20 },
    ],
  },
};

/** 配る書き出し。表示の設定のボタンを出し、コメントのボタンは出さない */
export const Export: Story = { args: { comments: false } };

/** 絞り込みのボタンをコメントのボタンの左に配置し、絞っていないのでバッジを出さない */
export const Filter: Story = { args: { filter: true, onToggleFilter: fn(), comments: true, commentCount: 3 } };

/** 2 つの条件で絞り込み中。「絞り込み」の右にマーカーの色のバッジ「2」を出す */
export const FilterOn: Story = {
  args: { filter: true, filterCount: 2, onToggleFilter: fn(), comments: true, commentCount: 3 },
};

/** 絞り込みのドロワーを開いている。ボタンを枠と面で選んだ見た目にする */
export const FilterOpen: Story = {
  args: { filter: true, filterCount: 2, filterOpen: true, onToggleFilter: fn(), comments: true, commentCount: 3 },
};

/** 幅 901〜1100px で、絞り込み・表示の設定・コメントのボタンを出し、差分を表示している間。3 つのボタンと「変更履歴」の文字を隠してアイコン（件数・バッジは残す）だけにし、札に 5.5em 以上の幅を回して、トップバーもページも横にはみ出さない。幅 1101px 以上ではボタンの文字を出し、札は 5.5em 以上を保ったまま題名の側を縮める */
export const FilterDiffMedium: Story = {
  args: {
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    diffPoint: { name: "フェーズの切り方を見直しに戻す", sub: "10/04 14:45" },
    onOpenHistory: fn(),
  },
};

/** サーバーにつながらず、絞り込み・表示の設定・コメントのボタンを出し、差分を表示している間。幅 1440px 以下では、3 つのボタンと「変更履歴」の文字を隠し、接続の状態を「つながりません」だけにして、トップバーもページも横にはみ出さない（幅 900px 以下はマーカーだけにする）。札は 5.5em 以上を取る */
export const FilterDiffOffline: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    diffPoint: { name: "フェーズの切り方を見直しに戻す", sub: "10/04 14:45" },
    onOpenHistory: fn(),
  },
};

/** 幅 390px。絞り込みのボタンの文字を隠し、アイコンとバッジだけにする */
export const FilterNarrow: Story = {
  args: { filter: true, filterCount: 1, onToggleFilter: fn(), comments: true, commentCount: 3 },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

// 配信の画面のトップバーは余白なしで表示幅いっぱいに出るため、狭い幅のストーリーも余白を付けない
const narrowViewport = {
  parameters: {
    layout: "fullscreen",
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
} satisfies Story;

/** 幅 390〜900px で、サーバーにつながらず、絞り込み・表示の設定・コメントのボタンを出し、差分を表示している間。接続の状態をマーカーだけにし、要素の間隔は差分を出している間のどの幅でも 8px にする。幅 480px 以下ではツール名のマーカーも隠す。トップバーもページも横にはみ出さず、札は 5.5em 以上を取る */
export const FilterDiffOfflineNarrow: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    diffPoint: { name: "フェーズの切り方を見直しに戻す", sub: "10/04 14:45" },
    onOpenHistory: fn(),
  },
  ...narrowViewport,
};

/** 幅 390〜900px で、サーバーにつながらず、絞り込み・表示の設定・コメント・変更履歴のボタンを出し、差分を表示していない間。接続の状態をマーカーだけにし、幅 481〜900px は要素の間隔を 8px に詰めて、トップバーもページも横にはみ出さない */
export const FilterOfflineNarrow: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    onOpenHistory: fn(),
  },
  ...narrowViewport,
};

/** 幅 390〜900px で、サーバーにつながり、絞り込み・表示の設定・コメント・変更履歴のボタンを出し、差分を表示していない間。幅 481〜900px は要素の間隔を 8px に詰めて、トップバーもページも横にはみ出さない */
export const FilterHistoryNarrow: Story = {
  args: {
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    onOpenHistory: fn(),
  },
  ...narrowViewport,
};

/** 幅 390〜900px で、サーバーにつながり、絞り込み・表示の設定・コメントのボタンを出し、差分を表示している間。要素の間隔は差分を出している間のどの幅でも 8px にし、トップバーもページも横にはみ出さず、札は 5.5em 以上を取る */
export const FilterDiffNarrow: Story = {
  args: {
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    diffPoint: { name: "フェーズの切り方を見直しに戻す", sub: "10/04 14:45" },
    onOpenHistory: fn(),
  },
  ...narrowViewport,
};

// 幅 320〜389px のストーリーは、設計書の見せ方の 4 つの幅（320・361・389・390px）を切り替えて見せる。既定は最も狭い 320px
const fitViewport = {
  parameters: {
    layout: "fullscreen",
    viewport: {
      options: {
        w320: { name: "幅 320px", styles: { width: "320px", height: "568px" } },
        w361: { name: "幅 361px", styles: { width: "361px", height: "844px" } },
        w389: { name: "幅 389px", styles: { width: "389px", height: "844px" } },
        w390: { name: "幅 390px", styles: { width: "390px", height: "844px" } },
      },
    },
  },
  globals: { viewport: { value: "w320", isRotated: false } },
} satisfies Story;

/** 幅 320〜389px で、サーバーにつながり、絞り込み・表示の設定・コメント・変更履歴のボタンを出し、差分を表示していない間。ツール名の文字を隠し（マーカーは残す）、マーカーだけのボタンを高さ 32px・幅 28px に統一して縮ませず、要素の間隔 1px・左右の余白 8px、表示の設定・絞り込み・コメントのボタンの左右の余白 2px・ボタンの中のマーカーと件数の間隔 2px に詰める。ボタンを 1 つも隠さず、絞り込みのバッジ 2 桁・コメントの件数 `99+` までトップバーもページも横にはみ出さない */
export const FitNarrowest: Story = {
  args: {
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    onOpenHistory: fn(),
  },
  ...fitViewport,
};

/** 幅 320〜389px で、サーバーにつながり、絞り込み・表示の設定・コメントのボタンを出し、差分を表示している間。`FitNarrowest` の詰め方に加えてツール名のマーカーも隠し、差分の間の要素の間隔も 1px にする。札は空いた幅まで伸び、どの幅でも 5.5em 以上を取る。トップバーもページも横にはみ出さない */
export const FitNarrowestDiff: Story = {
  args: {
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    diffPoint: { name: "前回開いてから", sub: "10/04 13:05 より後" },
    onOpenHistory: fn(),
  },
  ...fitViewport,
};

/** 幅 320〜389px で、サーバーにつながらず、絞り込み・表示の設定・コメント・変更履歴のボタンを出し、差分を表示していない間。`FitNarrowest` と同じ詰め方で、接続の状態はマーカーだけにする。ツール名のマーカーは残す。トップバーもページも横にはみ出さない */
export const FitNarrowestOffline: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    onOpenHistory: fn(),
  },
  ...fitViewport,
};

/** 幅 320〜389px で、サーバーにつながらず、絞り込み（バッジ 2 桁）・表示の設定・コメント（`99+`）のボタンを出し、差分を表示している間。収める中身が最も広い組み合わせ。`FitNarrowestDiff` と同じ詰め方で、接続の状態はマーカーだけにする。札はどの幅でも 5.5em 以上を取り、トップバーもページも横にはみ出さない */
export const FitNarrowestOfflineDiff: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 12,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 120,
    diffPoint: { name: "前回開いてから", sub: "10/04 13:05 より後" },
    onOpenHistory: fn(),
  },
  ...fitViewport,
};

/** 幅 320〜389px で、サーバーにつながり、絞り込み（件数なし）・表示の設定・コメント（0 件）・変更履歴のボタンを出し、差分を表示していない間。`FitNarrowest` と同じ詰め方で、件数の札を持たない表示の設定・絞り込みのボタンも幅 `--target-min`（24px）を割らず、マーカーを中央に配置する */
export const FitNarrowestNoCount: Story = {
  args: {
    filter: true,
    filterCount: 0,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 0,
    onOpenHistory: fn(),
  },
  ...fitViewport,
};

// 幅 390〜480px のストーリーは、この範囲の両端（390px・480px）を切り替えて見せる。既定は 390px
const fitWideViewport = {
  parameters: {
    layout: "fullscreen",
    viewport: {
      options: {
        w390: { name: "幅 390px", styles: { width: "390px", height: "844px" } },
        w480: { name: "幅 480px", styles: { width: "480px", height: "844px" } },
      },
    },
  },
  globals: { viewport: { value: "w390", isRotated: false } },
} satisfies Story;

/** 幅 390〜480px で、サーバーにつながり、絞り込み（バッジ 2 桁）・表示の設定・コメント（`99+`）・変更履歴のボタンを出し、差分を表示していない間。件数の札に `data-wide` が付くが、差分の札も接続の状態も出していないので詰め方は `FilterHistoryNarrow` と同じ。トップバーもページも横にはみ出さない */
export const FitWide: Story = {
  args: {
    filter: true,
    filterCount: 12,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 120,
    onOpenHistory: fn(),
  },
  ...fitWideViewport,
};

/** 幅 390〜480px で、サーバーにつながり、絞り込み（バッジ 2 桁）・表示の設定・コメント（`99+`）のボタンを出し、差分を表示している間。件数の札に `data-wide` があり差分の札を出しているので、`FitNarrowestDiff` と同じ詰め方（ツール名の文字とマーカーを隠し、要素の間隔 1px・左右の余白 8px、マーカーだけのボタンを幅 28px、3 つのボタンの左右の余白とマーカーと件数の間隔 2px）にする。札はどの幅でも `5.5em` 以上を取り、トップバーもページも横にはみ出さない。幅 481px 以上は `FilterDiffNarrow` と同じ */
export const FitWideDiff: Story = {
  args: {
    filter: true,
    filterCount: 12,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 120,
    diffPoint: { name: "前回開いてから", sub: "10/04 13:05 より後" },
    onOpenHistory: fn(),
  },
  ...fitWideViewport,
};

/** 幅 390〜480px で、サーバーにつながらず、絞り込み（バッジ 2 桁）・表示の設定・コメント（`99+`）・変更履歴のボタンを出し、差分を表示していない間。件数の札に `data-wide` があり接続の状態を出しているので、`FitNarrowestOffline` と同じ詰め方（ツール名の文字を隠し、マーカーは残す）にする。トップバーもページも横にはみ出さない。幅 481px 以上は `FilterOfflineNarrow` と同じ */
export const FitWideOffline: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 12,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 120,
    onOpenHistory: fn(),
  },
  ...fitWideViewport,
};

/** 幅 390〜480px で、サーバーにつながらず、絞り込み（バッジ 2 桁）・表示の設定・コメント（`99+`）のボタンを出し、差分を表示している間。`FitNarrowestOfflineDiff` と同じ詰め方で、接続の状態はマーカーだけにする。札はどの幅でも `5.5em` 以上を取り、トップバーもページも横にはみ出さない。幅 481px 以上は `FilterDiffOfflineNarrow` と同じ */
export const FitWideOfflineDiff: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 12,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 120,
    diffPoint: { name: "前回開いてから", sub: "10/04 13:05 より後" },
    onOpenHistory: fn(),
  },
  ...fitWideViewport,
};

/** 幅 390〜480px で、サーバーにつながらず、絞り込み（件数なし）・表示の設定・コメント（`99+`）のボタンを出し、差分を表示している間。コメントの件数に `data-wide` が付き `FitWideOfflineDiff` と同じ詰め方になるので、件数の札を持たない表示の設定・絞り込みのボタンも幅 `--target-min`（24px）を割らず、マーカーを中央に配置する */
export const FitWideOfflineDiffNoFilter: Story = {
  args: {
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    filter: true,
    filterCount: 0,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 120,
    diffPoint: { name: "前回開いてから", sub: "10/04 13:05 より後" },
    onOpenHistory: fn(),
  },
  ...fitWideViewport,
};

/** 保存待ちが 5 件。絞り込みとコメントのボタンの間に、重ねた紙のマーカー・「保存待ち」・マーカーの色の塗りの件数「5」を出す */
export const Pending: Story = {
  args: { pending: true, pendingCount: 5, onTogglePending: fn(), filter: true, onToggleFilter: fn(), comments: true, commentCount: 3 },
};

/** 保存待ちのパネルを開いている。保存待ちのボタンを枠と面で選んだ見た目にし、コメントのボタンは選んでいない見た目のまま */
export const PendingOpen: Story = {
  args: { pending: true, pendingCount: 5, pendingOpen: true, onTogglePending: fn(), comments: true, commentCount: 3 },
};

/** 直前の保存で書き込めない編集があった。マーカーを警告に替え、件数の塗りを失敗の赤にする */
export const PendingBlocked: Story = {
  args: { pending: true, pendingCount: 3, pendingBlocked: true, onTogglePending: fn(), comments: true, commentCount: 3 },
};

/** 保存待ちが 100 件以上。件数を 99+ にし、読み上げの名前には実際の件数を持つ */
export const PendingMany: Story = {
  args: { pending: true, pendingCount: 120, onTogglePending: fn(), comments: true, commentCount: 3 },
};

/** 幅 390px。保存待ちのボタンの文字を隠してマーカーと件数だけにし、ツール名の文字を隠す（マーカーは残す）。絞り込み・表示の設定・コメント・変更履歴のボタンを 1 つも隠さず、トップバーもページも横にはみ出さない */
export const PendingNarrow: Story = {
  args: {
    pending: true,
    pendingCount: 7,
    onTogglePending: fn(),
    filter: true,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 3,
    onOpenHistory: fn(),
  },
  parameters: {
    layout: "fullscreen",
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 幅 320〜389px で、保存待ち（99+）・絞り込み（バッジ 2 桁）・表示の設定・コメント（99+）・変更履歴のボタンを出す間。`FitNarrowest` の詰め方に保存待ちのボタンも加え（左右の余白 2px・マーカーと件数の間隔 2px・幅の下限 `--target-min`）、トップバーもページも横にはみ出さない */
export const PendingFitNarrowest: Story = {
  args: {
    pending: true,
    pendingCount: 120,
    onTogglePending: fn(),
    filter: true,
    filterCount: 12,
    onToggleFilter: fn(),
    comments: true,
    commentCount: 120,
    onOpenHistory: fn(),
  },
  ...fitViewport,
};

/** 録音中。コメントのボタンの左隣に、失敗の色の枠線・マイクのアイコン・「音声入力中」・経過の時間のボタンを出す */
export const VoiceRecording: Story = { args: { comments: true, commentCount: 3, voice: { state: "recording", label: "D-022 へのコメント", elapsed: 12 }, onOpenVoice: fn() } };

/** 一時停止中。枠をトップバーの線の色に戻し、マイクのアイコンを一時停止のアイコンに替えて、止まった経過の時間を出す */
export const VoicePaused: Story = { args: { comments: true, commentCount: 3, voice: { state: "paused", label: "D-022 へのコメント", elapsed: 12 }, onOpenVoice: fn() } };

/** 文字起こし中。アイコンを回るマーカーに替え、「文字起こし中」にして、枠をトップバーの線の色にする */
export const VoiceTranscribing: Story = { args: { comments: true, commentCount: 3, voice: { state: "transcribing", label: "D-022 へのコメント", elapsed: 0 }, onOpenVoice: fn() } };

/** 幅 390px の録音中。マイクのアイコンだけのボタンにし、名前は読み上げとツールチップに持つ */
export const VoiceRecordingNarrow: Story = {
  args: { comments: true, commentCount: 3, voice: { state: "recording", label: "D-022 へのコメント", elapsed: 12 }, onOpenVoice: fn() },
  parameters: {
    layout: "fullscreen",
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 録音中に行き先の項目が削除され、録音を破棄した。トップバーの下のバーに理由を出し、× で閉じる */
export const VoiceDiscarded: Story = { args: { comments: true, commentCount: 3, voiceNotice: { kind: "discarded", text: "D-022 が削除されたため、録音を破棄しました。" }, onOpenVoice: fn(), onDismissVoiceNotice: fn() } };

/** 入力欄が画面に無い間に、レビュー中への追加に失敗した。バーに理由と「入力欄を開く」を出す */
export const VoiceFailed: Story = { args: { comments: true, commentCount: 3, voiceNotice: { kind: "failed", text: "D-022 へのコメントをレビューに追加できませんでした。文字起こしの結果は入力欄に残しています。" }, onOpenVoice: fn(), onDismissVoiceNotice: fn() } };

/** 読み込み直した後に残っている録音がある。バーに録音の行き先と長さ、「入力欄を開く」を出し、扱うまで × を出さない */
export const VoiceRestorable: Story = { args: { comments: true, commentCount: 3, voiceNotice: { kind: "restorable", text: "D-022 へのコメントの録音（0:42）が残っています。入力欄を開いて文字起こしするか破棄してください。" }, onOpenVoice: fn() } };

/** 読み込み直す間に行き先が無くなった、残っている録音がある。バーで文字起こしか破棄を選ぶ */
export const VoiceOrphan: Story = { args: { comments: true, commentCount: 3, voiceNotice: { kind: "orphan", text: "D-022 が無くなったため、残っている録音（0:42）を入れる入力欄がありません。文字起こしして結果をコピーするか、破棄してください。" }, onTranscribeVoiceNotice: fn(), onDiscardVoiceNotice: fn() } };

/** 行き先が無い録音の文字起こし中。「破棄」「文字起こし」を押せなくし、進行中を出す */
export const VoiceOrphanTranscribing: Story = { args: { comments: true, commentCount: 3, voiceNotice: { kind: "orphan-transcribing", text: "D-022 が無くなったため、残っている録音（0:42）を入れる入力欄がありません。文字起こししています。" }, onTranscribeVoiceNotice: fn(), onDiscardVoiceNotice: fn() } };

/** 行き先が無い録音の文字起こしの失敗。理由を出し、残っている録音を保ったまま「破棄」「文字起こし」を再び押せる */
export const VoiceOrphanFailed: Story = { args: { comments: true, commentCount: 3, voiceNotice: { kind: "orphan-failed", text: "残っている録音（0:42）を文字起こしできませんでした。録音は残しています。もう一度文字起こしするか、破棄してください。" }, onTranscribeVoiceNotice: fn(), onDiscardVoiceNotice: fn() } };

/** 狭い幅の行き先が無い録音の通知。ボタンは次の行に折り返して出す */
export const VoiceOrphanNarrow: Story = {
  args: { comments: true, commentCount: 3, voiceNotice: { kind: "orphan", text: "D-022 が無くなったため、残っている録音（0:42）を入れる入力欄がありません。文字起こしして結果をコピーするか、破棄してください。" }, onTranscribeVoiceNotice: fn(), onDiscardVoiceNotice: fn() },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 行き先が無い録音の文字起こしの結果。バーに結果とコピーのボタンを出す */
export const VoiceOrphanResult: Story = { args: { comments: true, commentCount: 3, voiceNotice: { kind: "orphan-result", text: "残っていた録音を文字起こししました。結果をコピーして、ほかの入力欄に貼り付けてください。", result: "案 A にする。ただし B の比較の表も残しておきたい。" }, onCopyVoiceNotice: fn(), onDismissVoiceNotice: fn() } };

/** 行き先が無い録音の破棄の確認。「破棄」を押すと確認のモーダルを出す */
export const VoiceOrphanDiscardConfirm: Story = {
  args: { comments: true, commentCount: 3, voiceNotice: { kind: "orphan", text: "D-022 が無くなったため、残っている録音（0:42）を入れる入力欄がありません。文字起こしして結果をコピーするか、破棄してください。" }, onTranscribeVoiceNotice: fn(), onDiscardVoiceNotice: fn() },
  play: async ({ canvasElement }) => {
    await userEvent.click(await within(canvasElement).findByRole("button", { name: "破棄" }));
    await expect(await screen.findByRole("dialog", { name: "残っている録音を破棄しますか" })).toBeVisible();
  },
};

/** 録音を端末に残せない。録音は続け、バーに理由を出して × で閉じる */
export const VoiceNotSaved: Story = { args: { comments: true, commentCount: 3, voice: { state: "recording", label: "D-022 へのコメント", elapsed: 5 }, voiceNotice: { kind: "not-saved", text: "この端末に録音を残せないため、ページが読み込み直されると録音が失われます。" }, onOpenVoice: fn(), onDismissVoiceNotice: fn() } };

/** 録音中に資料の動画・音声の再生を押した。再生せずに録音を続け、バーに録音中のため再生できないことを出し、× で閉じる。入力欄へは音声入力中の表示から移る */
export const VoicePlaybackBlocked: Story = {
  args: { comments: true, commentCount: 3, voice: { state: "recording", label: "D-022 へのコメント", elapsed: 18 }, voiceNotice: { kind: "playback-blocked", text: "録音中のため、動画・音声を再生できません。録音を終えてから再生してください。" }, onOpenVoice: fn(), onDismissVoiceNotice: fn() },
};

/** 狭い幅の録音中の再生の通知。文は 1 行に折りたたみ、開閉のボタンで全文を開く */
export const VoicePlaybackBlockedNarrow: Story = {
  args: { comments: true, commentCount: 3, voice: { state: "recording", label: "D-022 へのコメント", elapsed: 18 }, voiceNotice: { kind: "playback-blocked", text: "録音中のため、動画・音声を再生できません。録音を終えてから再生してください。" }, onOpenVoice: fn(), onDismissVoiceNotice: fn() },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 録音中に音声が一定時間届かなくなった。録音は止めて再開を出さず（音声入力中の表示も出さない）、途切れるまでの長さと文字起こしか破棄できることを出し、扱うまで × を出さない */
export const VoiceStalled: Story = {
  args: { comments: true, commentCount: 3, voiceNotice: { kind: "stalled", text: "D-022 へのコメントの録音が途切れました。途切れるまでの録音（0:42）は残っています。入力欄を開いて文字起こしするか破棄してください。" }, onOpenVoice: fn() },
};

/** 狭い幅の録音の途切れの通知 */
export const VoiceStalledNarrow: Story = {
  args: { comments: true, commentCount: 3, voiceNotice: { kind: "stalled", text: "D-022 へのコメントの録音が途切れました。途切れるまでの録音（0:42）は残っています。入力欄を開いて文字起こしするか破棄してください。" }, onOpenVoice: fn() },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 狭い幅の録音の途切れの通知で、行き先の名前が長い。文は 1 行に折りたたみ、開閉のボタンと「入力欄を開く」を押し出さない */
export const VoiceStalledLongLabelNarrow: Story = {
  args: { comments: true, commentCount: 3, voiceNotice: { kind: "stalled", text: "「プレビューの画面（概要・検討事項・タスク・資料・詳細パネル）を見本に沿って作るための話し合いで、録音中の再生の扱いを決める」への返信の録音が途切れました。途切れるまでの録音（0:42）は残っています。入力欄を開いて文字起こしするか破棄してください。" }, onOpenVoice: fn() },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 狭い幅の録音の途切れの通知の全文を開いた。文をバーの中で折り返し、開閉のボタンで 1 行に戻す */
export const VoiceStalledLongLabelNarrowExpanded: Story = {
  ...VoiceStalledLongLabelNarrow,
  play: ({ canvasElement }) => openBandText(canvasElement),
};

/** 狭い幅の行き先が無い録音の文字起こしの結果。結果は次の行に折り返して出す */
export const VoiceOrphanResultNarrow: Story = {
  args: { comments: true, commentCount: 3, voiceNotice: { kind: "orphan-result", text: "残っていた録音を文字起こししました。結果をコピーして、ほかの入力欄に貼り付けてください。", result: "案 A にする。ただし B の比較の表も残しておきたい。" }, onCopyVoiceNotice: fn(), onDismissVoiceNotice: fn() },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 重なった ID の通知を出している。タブのバーの下にバーを出し、本文を下げる */
export const DuplicateIds: Story = {
  args: { duplicateIds: [{ id: "D-12", kind: "検討事項" }], onOpenDuplicate: fn(), onCloseDuplicate: fn() },
};

/** MindStella のセッションの再起動に失敗している。タブのバーの下に状態のバー（理由と「再起動」）を出し、本文を下げる */
export const SessionFailed: Story = {
  args: { sessionStatus: { kind: "failed", reason: "空いたアカウントがありません。", retrying: false }, onRestartSession: fn(), onCloseSessionWarning: fn() },
};

/** ワークスペースがクローズしている。タブのバーの下に状態のバー（「クローズしています」と「開き直す」）を出し、本文を下げる */
export const SessionClosed: Story = {
  args: { sessionStatus: { kind: "closed", reopening: false, error: null }, onReopenWorkspace: fn() },
};

/** バックグラウンド待ち。タブのバーの下に状態のバー（待っている作業の件数）を出し、本文を下げる */
export const SessionWaiting: Story = {
  args: { sessionStatus: { kind: "waiting", items: [{ kind: "task", id: "a1", name: "設計書の影響範囲を調べる", startedAt: "2026-12-29T11:14:00+00:00" }] } },
};

/** 幅ごとのビューポート（更新のボタンのストーリーで使用する） */
const refreshViewports = {
  viewport: {
    options: {
      w320: { name: "幅 320px", styles: { width: "320px", height: "568px" } },
      w390: { name: "幅 390px", styles: { width: "390px", height: "844px" } },
      w720: { name: "幅 720px", styles: { width: "720px", height: "844px" } },
      w1280: { name: "幅 1280px", styles: { width: "1280px", height: "800px" } },
    },
  },
};

/** つながっている間の更新のボタン。接続の状態の位置に回る矢印だけを出し、名前はツールチップと読み上げに持つ */
export const Refresh: Story = {
  args: { comments: true, commentCount: 3, filter: true, onToggleFilter: fn(), onRefresh: fn(), onOpenHistory: fn() },
  parameters: refreshViewports,
  globals: { viewport: { value: "w1280", isRotated: false } },
};

/** 反映を保留している間（入力中・音声入力中の書き換え）。更新のボタンの右上に点を出し、ツールチップは「更新があります」 */
export const RefreshStale: Story = {
  args: { comments: true, commentCount: 3, filter: true, onToggleFilter: fn(), onRefresh: fn(), onOpenHistory: fn(), stale: true },
  parameters: refreshViewports,
  globals: { viewport: { value: "w1280", isRotated: false } },
};

/** 再接続して読み込み直している間。更新のボタンを回る読み込み中のアイコンにして押せなくする */
export const Refreshing: Story = {
  args: { comments: true, commentCount: 3, onRefresh: fn(), refreshing: true },
  parameters: refreshViewports,
  globals: { viewport: { value: "w1280", isRotated: false } },
};

/** サーバーにつながらない間。つながらないマーカーのすぐ右に更新のボタンを出す */
export const RefreshOffline: Story = {
  args: { comments: true, commentCount: 3, filter: true, onToggleFilter: fn(), onRefresh: fn(), onOpenHistory: fn(), connection: "offline", readAt: "2026-10-04T02:21:00+00:00" },
  parameters: refreshViewports,
  globals: { viewport: { value: "w1280", isRotated: false } },
};

/** 幅 390px でつながらない間に音声入力中。つながらないマーカー・更新のボタン・音声入力中の表示と経過時間が並んでも横にはみ出さない */
export const RefreshOfflineVoiceNarrow: Story = {
  args: {
    comments: true,
    commentCount: 3,
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    pending: true,
    pendingCount: 4,
    onTogglePending: fn(),
    onRefresh: fn(),
    onOpenHistory: fn(),
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    voice: { state: "recording", label: "TH-12 への返信", elapsed: 12 },
    onOpenVoice: fn(),
  },
  parameters: refreshViewports,
  globals: { viewport: { value: "w390", isRotated: false } },
};

/** 幅 390px で反映を保留したまま音声入力中。点つきの更新のボタン・音声入力中の表示が並んでも横にはみ出さない */
export const RefreshStaleVoiceNarrow: Story = {
  args: {
    comments: true,
    commentCount: 3,
    filter: true,
    filterCount: 2,
    onToggleFilter: fn(),
    pending: true,
    pendingCount: 4,
    onTogglePending: fn(),
    onRefresh: fn(),
    onOpenHistory: fn(),
    stale: true,
    voice: { state: "recording", label: "TH-12 への返信", elapsed: 12 },
    onOpenVoice: fn(),
  },
  parameters: refreshViewports,
  globals: { viewport: { value: "w390", isRotated: false } },
};

/** 幅 320px で全ての表示とボタンが並ぶ（つながらない・差分の表示・音声入力中・件数 99+）。横にはみ出さない */
export const RefreshNarrowest: Story = {
  args: {
    comments: true,
    commentCount: 120,
    filter: true,
    filterCount: 12,
    onToggleFilter: fn(),
    pending: true,
    pendingCount: 4,
    onTogglePending: fn(),
    onRefresh: fn(),
    onOpenHistory: fn(),
    diffPoint: { name: "前回開いてから", sub: "10/04 13:05 より後" },
    connection: "offline",
    readAt: "2026-10-04T02:21:00+00:00",
    voice: { state: "recording", label: "TH-12 への返信", elapsed: 12 },
    onOpenVoice: fn(),
  },
  parameters: refreshViewports,
  globals: { viewport: { value: "w320", isRotated: false } },
};

/** 詰める間に、件数の札と未読の点を隣り合うボタンに並べる引数 */
const CROWDED_BADGES: Partial<TopbarProps> = {
  comments: true,
  commentCount: 3,
  commentsUnread: true,
  filter: true,
  filterCount: 3,
  onToggleFilter: fn(),
  pending: true,
  pendingCount: 4,
  onTogglePending: fn(),
  onRefresh: fn(),
  onOpenHistory: fn(),
};

const CROWDED = { parameters: refreshViewports, globals: { viewport: { value: "w390", isRotated: false } } };

/** 詰める間の件数の札が 1 桁で、未読がある。札はボタンの枠の外側まで切れずに出し、未読の点はアイコンの右下に出す */
export const CrowdedBadges: Story = { ...CROWDED, args: CROWDED_BADGES };

/** 詰める間の件数の札が 2 桁で、未読がある。札の全体を右隣のボタンより手前に出す */
export const CrowdedBadgesWide: Story = { ...CROWDED, args: { ...CROWDED_BADGES, filterCount: 12, pendingCount: 12, commentCount: 12 } };

/** 詰める間の件数の札が `99+` で、未読がある */
export const CrowdedBadgesMany: Story = { ...CROWDED, args: { ...CROWDED_BADGES, filterCount: 12, pendingCount: 120, commentCount: 120 } };

/** 詰める間のコメントの件数が 0 件で、未読がある。塗りの無い 0 の札と、未読の点を出す */
export const CrowdedBadgesZero: Story = { ...CROWDED, args: { ...CROWDED_BADGES, filterCount: 0, commentCount: 0 } };

const SESSION: NonNullable<TopbarProps["session"]> = {
  activity: "working",
  now: new Date("2026-12-31T05:32:00+00:00"),
  info: {
    context: { percent: 42, used: 420_000, limit: 1_000_000 },
    usage: { fiveHour: { percent: 24, resetsAt: "2026-12-31T09:00:00+00:00" }, weekly: { percent: 27, resetsAt: "2027-01-04T00:00:00+00:00" } },
    model: "claude-haiku-5-5",
    effort: "high",
    account: "account-a",
    work: { startedAt: "2026-12-31T05:22:00+00:00" },
    tmux: { name: "mindstella-tech-notes-8ad443", command: "tmux attach-session -t '=mindstella-tech-notes-8ad443'" },
  },
};

/** セッションが作業中。題名の右に、回る輪のアイコン */
export const SessionWorking: Story = { args: { comments: true, commentCount: 3, session: SESSION } };

/** セッションがバックグラウンド待ち。砂時計のアイコン */
export const SessionBackground: Story = { args: { comments: true, commentCount: 3, session: { ...SESSION, activity: "background" } } };

/** セッションが待機。キーボードのアイコン */
export const SessionIdle: Story = { args: { comments: true, commentCount: 3, session: { ...SESSION, activity: "idle" } } };

/** セッションが停止。電源を切ったアイコン */
export const SessionStopped: Story = { args: { comments: true, commentCount: 3, session: { ...SESSION, activity: "stopped" } } };

/** サーバーにつながらず、セッションの状態を取得できない。疑問符のアイコン */
export const SessionUnknown: Story = { args: { comments: true, commentCount: 3, connection: "offline", readAt: "2026-10-04T02:21:00+00:00", session: { ...SESSION, activity: "unknown" } } };

/** 幅 320px で、`RefreshNarrowest` に状態のアイコンが加わる。横にはみ出さない */
export const SessionNarrowest: Story = { ...RefreshNarrowest, args: { ...RefreshNarrowest.args, session: { ...SESSION, activity: "unknown" } } };

/** 幅 390px で、`RefreshOfflineVoiceNarrow` に状態のアイコンが加わる。横にはみ出さない */
export const SessionNarrow: Story = { ...RefreshOfflineVoiceNarrow, args: { ...RefreshOfflineVoiceNarrow.args, session: { ...SESSION, activity: "unknown" } } };
