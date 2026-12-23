// ライブラリの読み込み中の表示のストーリー
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";

import { LibraryLoading } from "@/shared/components/library-loading";
import { useThemeStore } from "@/shared/stores/theme-store";

/** 読み込みを始めてから `elapsed` ミリ秒の時点から描く */
const LoadingAfter = ({ elapsed, target }: { elapsed: number; target?: string }) => {
  const [startedAt] = useState(() => performance.now() - elapsed);
  return <LibraryLoading startedAt={startedAt} {...(target === undefined ? {} : { target })} />;
};

const meta = {
  title: "Shared/LibraryLoading",
  component: LibraryLoading,
  args: { startedAt: 0 },
} satisfies Meta<typeof LibraryLoading>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 待ちが 1 秒未満のとき。1 行分の高さのみを確保する。1 秒後に Loading へ替わる */
export const Waiting: Story = { render: () => <LoadingAfter elapsed={0} /> };

/** 待ちが 1 秒以上になったとき。回るアイコンと文言を出す */
export const Loading: Story = { render: () => <LoadingAfter elapsed={2000} /> };

/** 待ちが 10 秒以上になったとき。同じ位置の文言を、時間がかかっていることを伝える文言に替える */
export const Slow: Story = { render: () => <LoadingAfter elapsed={11_000} /> };

/** 本文以外のとき。文言に、読み込んでいるものの名前を入れる */
export const TargetNamed: Story = { render: () => <LoadingAfter elapsed={2000} target="関連する場所" /> };

/** ダーク。アイコンと文言は、ダークの補足の文字の色にする */
export const Dark: Story = {
  render: () => <LoadingAfter elapsed={2000} />,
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
