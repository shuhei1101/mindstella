// スレッドの見出しのタイトルのストーリー（1 行に省略・全文を開く・短いタイトル・長い英字の 1 単語・ID のリンク）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { ThreadTitle } from "@/shared/components/thread-title";
import type { LookupRecordId, RecordIdTarget } from "@/shared/core/record-ids";

const SIX_LINES = "長文の書き込みで始めたスレッドのタイトルで、コメントの一覧のパネルの幅では何行にも折り返す。見出しは書き込みの並びの位置によらず 1 行にして末尾を省略の記号にし、全文はタイトルの下の行の「続きを表示」で開く。";

/** 見本の記録にある ID と中身（D-99 は記録に無い） */
const TARGETS: Record<string, RecordIdTarget> = {
  "D-1": { id: "D-1", kind: "item", title: "保存先の決め方", kindLabel: "検討事項", status: "未決定" },
  "TH-1": { id: "TH-1", kind: "thread", title: "保存先の候補", kindLabel: "スレッド", status: "オープン" },
};

const lookup: LookupRecordId = (id) => TARGETS[id] ?? null;

const meta = {
  title: "Shared/ThreadTitle",
  component: ThreadTitle,
  args: { title: SIX_LINES, lookup },
  // コメントの一覧のパネルと同じ幅の見出しに配置する
  decorators: [
    (Story) => (
      <div className="w-96 max-w-full">
        <h2 className="m-0 flex items-center gap-2 border-b border-border px-3 py-2 text-body font-medium">
          <Story />
        </h2>
      </div>
    ),
  ],
} satisfies Meta<typeof ThreadTitle>;

export default meta;

type Story = StoryObj<typeof meta>;

const LONG_TEXT = "長文の音声入力の書き込みから作ったスレッドのタイトル。".repeat(120);

const LONG_WORD = "configuration-of-the-preview-server-and-the-workspace-settings-file-path";

/** 1 行に収まらない長いタイトル。1 行にして末尾を「…」にし、タイトルの下の行に「続きを表示」を出す */
export const Truncated: Story = {};

/** 「続きを表示」を押した後。全文をパネルの幅で折り返して出し、下の行のボタンを「折りたたむ」にする */
export const Expanded: Story = {
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole("button", { name: "タイトルの続きを表示" }));
  },
};

/** 改行の無い 3000 文字を超えるタイトル。1 行にして、パネルの右端を超えない */
export const LongText: Story = { args: { title: LONG_TEXT } };

/** 改行の無い 3000 文字を超えるタイトルの全文。見出しの中でスクロールし、書き込みの並びを押し出さない */
export const LongTextExpanded: Story = {
  args: { title: LONG_TEXT },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole("button", { name: "タイトルの続きを表示" }));
  },
};

/** 1 行に収まる短いタイトル。省略せず、開閉のボタンを出さない */
export const Short: Story = { args: { title: "保存先の決め方の相談" } };

/** 1 単語の長い英字。1 行にして末尾を「…」にし、「続きを表示」を出す */
export const LongWord: Story = { args: { title: LONG_WORD } };

/** 1 単語の長い英字の全文。パネルの幅で折り返し、横にはみ出さない */
export const LongWordExpanded: Story = {
  args: { title: LONG_WORD },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole("button", { name: "タイトルの続きを表示" }));
  },
};

/** 記録にある D-1・TH-1 と記録に無い D-99 を持つタイトル。D-1・TH-1 はリンク、D-99 は文字のまま */
export const TitleIdLinks: Story = { args: { title: "D-1 の決め方（TH-1 の続き、D-99 は除く）" } };

/** ID のリンクを持つ長いタイトル。1 行にして末尾を「…」にし、見えている範囲の ID はリンクのまま */
export const TitleIdLinksTruncated: Story = { args: { title: `D-1 の決め方（TH-1 の続き、D-99 は除く）。${SIX_LINES}` } };
