// 保存待ちのマーカーのストーリー（部品設計『保存待ちのマーカー.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { PendingMark } from "@/shared/components/pending-mark";
import { useThemeStore } from "@/shared/stores/theme-store";

import classes from "./pending-mark.stories.module.css";

const meta = {
  title: "Shared/PendingMark",
  component: PendingMark,
  args: { kind: "pending" },
} satisfies Meta<typeof PendingMark>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 書き換え・追加の編集。マーカーの色の破線のブロック、重ねた紙のマーカーと「保存待ち」 */
export const Pending: Story = { args: { kind: "pending" } };

/** 削除の編集。文字色の破線のブロック、ゴミボックスのマーカーと「保存で削除」 */
export const Remove: Story = { args: { kind: "remove" } };

/** 保存で書き込めなかった編集。失敗の赤の実線のブロック、警告のマーカーと「書き込めない」 */
export const Blocked: Story = { args: { kind: "blocked" } };

/** マーカーだけの書き換え・追加。幅 20px・高さ 18px の破線のブロックに重ねた紙のマーカーだけ */
export const PendingCompact: Story = { args: { kind: "pending", compact: true } };

/** マーカーだけの削除 */
export const RemoveCompact: Story = { args: { kind: "remove", compact: true } };

/** マーカーだけの書き込めない編集 */
export const BlockedCompact: Story = { args: { kind: "blocked", compact: true } };

/** ダークで 3 種類を並べる。マーカーの色・文字色・失敗の赤はダークのトークンで読み込める濃さにする */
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
  render: () => {
    return (
      <div className={classes.box}>
        <PendingMark kind="pending" />
        <PendingMark kind="remove" />
        <PendingMark kind="blocked" />
      </div>
    );
  },
};
