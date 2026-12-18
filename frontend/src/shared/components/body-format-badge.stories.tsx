// 本文の形式の札のストーリー（部品設計『本文の形式の札.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { BodyFormatBadge } from "@/shared/components/body-format-badge";
import { StatusMark } from "@/shared/components/icon";
import { WithdrawnBadge } from "@/shared/components/withdrawn-badge";

import classes from "./body-format-badge.stories.module.css";

const meta = {
  title: "Shared/BodyFormatBadge",
  component: BodyFormatBadge,
  args: { format: "md" },
} satisfies Meta<typeof BodyFormatBadge>;

export default meta;

type Story = StoryObj<typeof meta>;

/** Markdown の資料。背景を敷かず、細い枠と `MD` の文字 */
export const Markdown: Story = { args: { format: "md" } };

/** HTML の資料。背景の面を敷いた `HTML` の文字 */
export const Html: Story = { args: { format: "html" } };

/** 種類・状態の札（完成）・取り下げの札と並べ、等幅の文字と背景で見分けられることを見せる */
export const BesideOtherBadges: Story = {
  args: { format: "html" },
  render: (args) => (
    <div className={classes.box}>
      <BodyFormatBadge {...args} />
      <span data-status="完成" className={classes.label}>
        <StatusMark status="完成" />
        完成
      </span>
      <WithdrawnBadge />
    </div>
  ),
};
