// 切り替えのボタンの組のストーリー（部品設計『切り替えのボタンの組.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { SegmentedButtons } from "@/shared/components/segmented-buttons";

import classes from "./segmented-buttons.stories.module.css";

const meta = {
  title: "Shared/SegmentedButtons",
  component: SegmentedButtons,
  args: {
    label: "表示形式",
    items: [
      { value: "cards", label: "カード", icon: "cards" },
      { value: "board", label: "ボード", icon: "board" },
      { value: "table", label: "表", icon: "table" },
    ],
    value: "cards",
    onChange: fn(),
    className: classes.fixed ?? "",
  },
} satisfies Meta<typeof SegmentedButtons>;

export default meta;

type Story = StoryObj<typeof meta>;

/** アイコンつきの 3 つから先頭を選んでいる。幅 96px・高さ 24px */
export const Filled: Story = {};

/** 文字のみの 2 つから先頭を選んでいる outline */
export const Outline: Story = {
  args: {
    label: "本文の差分の見せ方",
    items: [
      { value: "rendered", label: "描いた結果" },
      { value: "source", label: "原文の差分" },
    ],
    value: "rendered",
    variant: "outline",
    className: "",
  },
};

/** 選んでいないボタンにキーボードのフォーカスを配置した。マーカーの色の輪を出す */
export const FocusOnOther: Story = {
  play: ({ canvasElement }) => {
    canvasElement.querySelector<HTMLElement>('[data-view="board"]')?.focus({ focusVisible: true });
  },
};

/** 件数つきの 3 つから先頭を選んでいる */
export const WithCount: Story = {
  args: {
    label: "スレッドの状態で絞る",
    items: [
      { value: "open", label: "オープン", count: 128 },
      { value: "closed", label: "クローズ", count: 12 },
      { value: "all", label: "すべて", count: 140 },
    ],
    value: "open",
    className: "",
  },
};
