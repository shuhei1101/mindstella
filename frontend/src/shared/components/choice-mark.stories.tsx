// 案の選択のマーカーのストーリー（部品設計『案の選択のマーカー.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { ChoiceMark } from "@/shared/components/choice-mark";
import { CommentMark } from "@/shared/components/comment-mark";

import classes from "./choice-mark.stories.module.css";

const meta = {
  title: "Shared/ChoiceMark",
  component: ChoiceMark,
} satisfies Meta<typeof ChoiceMark>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 単独。チェックのアイコンだけで、どの案を選んだかは出さない */
export const Default: Story = {};

/** コメントのマーカーと並べたとき。形状（線のピルと塗ったピル）と色で見分ける */
export const WithCommentMark: Story = {
  render: () => (
    <span className={classes.label}>
      <ChoiceMark />
      <CommentMark count={3} />
    </span>
  ),
};
