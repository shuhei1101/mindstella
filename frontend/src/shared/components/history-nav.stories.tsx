// 詳細の履歴を戻る・進むボタンの組のストーリー（履歴の途中・先頭・末尾・1 件のみ）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { HistoryNav } from "@/shared/components/history-nav";

const meta = {
  title: "Shared/HistoryNav",
  component: HistoryNav,
  args: { canBack: true, canForward: true, onBack: fn(), onForward: fn() },
} satisfies Meta<typeof HistoryNav>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 前後のどちらにも移れる */
export const Both: Story = {};

/** 履歴の先頭。「前の項目へ戻る」を押せない見た目にする */
export const First: Story = { args: { canBack: false } };

/** 履歴の末尾。「次の項目へ進む」を押せない見た目にする */
export const Last: Story = { args: { canForward: false } };

/** 履歴が 1 件のみ。どちらも押せない見た目にする */
export const Single: Story = { args: { canBack: false, canForward: false } };
