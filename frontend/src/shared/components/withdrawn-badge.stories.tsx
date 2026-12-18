// 取り下げの札のストーリー（部品設計『取り下げの札.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { StatusMark } from "@/shared/components/icon";
import { WithdrawnBadge } from "@/shared/components/withdrawn-badge";

import classes from "./withdrawn-badge.stories.module.css";

const meta = {
  title: "Shared/WithdrawnBadge",
  component: WithdrawnBadge,
  args: {},
} satisfies Meta<typeof WithdrawnBadge>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 表の行・カードのタイトルの右に配置する大きさ。枠付きの × と「取り下げ」 */
export const Default: Story = {};

/** 詳細パネルのタイトルの右に配置する大きさ */
export const Large: Story = { args: { large: true } };

/** 検討事項の状態「取り下げ」・タスクの状態「中止」・資料の状態「完成」の札と並べ、枠の有無で見分けられることを見せる */
export const BesideStatusBadges: Story = {
  render: () => (
    <div className={classes.box}>
      {["取り下げ", "中止", "完成"].map((status) => (
        <span key={status} data-status={status} className={classes.label}>
          <StatusMark status={status} />
          {status}
        </span>
      ))}
      <WithdrawnBadge />
    </div>
  ),
};
