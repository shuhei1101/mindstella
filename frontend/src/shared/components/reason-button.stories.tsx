// 押せない理由を出すボタンのストーリー（押せる・押せない・押せない間のフォーカス）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, userEvent, within } from "storybook/test";

import { Icon } from "@/shared/components/icon";
import { ReasonButton } from "@/shared/components/reason-button";

const meta = {
  title: "Shared/ReasonButton",
  component: ReasonButton,
  args: { label: "一覧で場所を表示する", reason: null, onPress: fn(), children: <Icon name="locate" /> },
} satisfies Meta<typeof ReasonButton>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 押せる。ツールチップは `label` */
export const Enabled: Story = {};

/** 押せない。薄くして押せないカーソルにする */
export const Disabled: Story = { args: { reason: "表示しない種類のため、一覧で場所を表示できません。" } };

/** 押せない間にキーボードで移った。フォーカスの輪と、理由のツールチップを出す */
export const DisabledFocused: Story = {
  args: { reason: "絞り込みで一覧から除外されているため、一覧で場所を表示できません。" },
  play: async ({ canvasElement }) => {
    await userEvent.tab();
    await expect(within(canvasElement).getByRole("button", { name: "一覧で場所を表示する" })).toHaveFocus();
  },
};
