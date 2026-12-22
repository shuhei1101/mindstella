// 本文の読み込み中の表示のストーリー
import type { Meta, StoryObj } from "@storybook/react-vite";

import { BodyLoading } from "@/shared/components/body-loading";
import { useThemeStore } from "@/shared/stores/theme-store";

const meta = {
  title: "Shared/BodyLoading",
  component: BodyLoading,
} satisfies Meta<typeof BodyLoading>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 待ちが 1 秒を超えたとき。回るアイコンと文言を出す */
export const Loading: Story = {};

/** 待ちが 10 秒以上になったとき。同じ位置の文言を、時間がかかっていることを伝える文言に替える */
export const Slow: Story = { args: { slow: true } };

/** 文言を出さない案。回るアイコンのみを出し、読み上げの名前を付ける */
export const IconOnly: Story = { args: { iconOnly: true } };

/** ダーク。アイコンと文言は、ダークの補足の文字の色にする */
export const Dark: Story = {
  beforeEach: () => {
    // Mantine の配色は data-theme でなくテーマの状態に従うため、保存領域を書き換えずに状態ごとダークにする
    const before = useThemeStore.getState().theme;
    document.documentElement.dataset["theme"] = "dark";
    useThemeStore.setState({ theme: "dark" });
    return () => {
      document.documentElement.dataset["theme"] = before;
      useThemeStore.setState({ theme: before });
    };
  },
};
