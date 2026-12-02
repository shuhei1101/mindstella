// 通知のバーの本文の折りたたみのストーリー（状態ごと）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, within } from "storybook/test";

import { BandFold } from "@/shared/components/band-fold";

/** 1 行に収まらない通知の本文 */
const LONG_TEXT = "D-022 へのコメントの録音が途切れました。途切れるまでの録音（0:42）は残っています。入力欄を開いて文字起こしするか破棄してください。";

/** 幅 390px の画面 */
const NARROW = {
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

const meta = {
  title: "Shared/BandFold",
  component: BandFold,
  args: { role: "status", children: LONG_TEXT },
  // 通知のバーと同じ横並びのバーの中に配置する
  decorators: [
    (Story) => (
      <div className="flex items-center gap-2 border-b border-border bg-muted py-1 pr-1 pl-5 text-small text-foreground max-sm:pl-2.5">
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof BandFold>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 幅 1280px で長い本文。折りたたまずにバーの幅で折り返し、開閉のボタンを出さない */
export const Wide: Story = {
  parameters: {
    viewport: {
      options: { wide: { name: "幅 1280px", styles: { width: "1280px", height: "800px" } } },
    },
  },
  globals: { viewport: { value: "wide", isRotated: false } },
};

/** 幅 390px で 1 行に収まらない本文。1 行にして末尾を「…」にし、本文の右に開閉のボタンを出す */
export const Folded: Story = { ...NARROW };

/** 幅 390px で開閉のボタンを押した後。全文をバーの幅で折り返し、もう一度押すと 1 行に戻す */
export const Expanded: Story = {
  ...NARROW,
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getByRole("button", { name: "通知の全文を表示" }));
    await expect(within(canvasElement).getByRole("button", { name: "通知を折りたたむ" })).toHaveAttribute("aria-expanded", "true");
  },
};

/** 幅 390px で 1 行に収まる本文。省略せず、開閉のボタンを出さない */
export const Short: Story = { ...NARROW, args: { children: "録音を破棄しました。" } };

/** 幅 390px で切れ目の無い長い英字の本文。1 行にして末尾を「…」にし、開閉のボタンを押し出さない */
export const LongWord: Story = {
  ...NARROW,
  args: { children: "lease-rejected:account-a(5h=98%),account-b(5h=97%),account-c(weekly=100%),exit-code=-125,/home/user/.local/state/mindstella/workspaces/very-long-workspace-name" },
};
