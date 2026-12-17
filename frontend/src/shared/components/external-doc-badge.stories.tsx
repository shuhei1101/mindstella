// 外部の資料の札のストーリー（配信元・ブランチの長さと、詳細パネルの大きさ）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { ExternalDocBadge } from "@/shared/components/external-doc-badge";
import { WithdrawnBadge } from "@/shared/components/withdrawn-badge";

import classes from "./external-doc-badge.stories.module.css";

const meta = {
  title: "Shared/ExternalDocBadge",
  component: ExternalDocBadge,
  args: { external: { source: "ext", ref: "develop", path: "content/scripts/s1.mark.md" } },
} satisfies Meta<typeof ExternalDocBadge>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 一覧のカード・表の行の大きさ。「外部」の札と、配信元・ブランチの等幅の文字 */
export const Default: Story = {};

/** 詳細パネルの大きさ */
export const Large: Story = { args: { large: true } };

/** 長い配信元・ブランチ。幅に収まらない分は省略記号で切り、全文はツールチップに出す */
export const LongText: Story = {
  args: { external: { source: "aituber-characters-and-scripts", ref: "feature/script-writing-rules-for-long-stream", path: "content/scripts/2026/12/opening-greeting-and-comment-pickup.mark.md" } },
  render: (args) => (
    <div className={classes.box}>
      <ExternalDocBadge {...args} />
    </div>
  ),
};

/** 詳細の欄の折り返し。長い配信元・ブランチを切らずに折り返して全文を出す */
export const Wrapped: Story = {
  args: { ...LongText.args, large: true, wrap: true },
  render: (args) => (
    <div className={classes.box}>
      <ExternalDocBadge {...args} />
    </div>
  ),
};

/** 取り下げの札と並べ、「外部」の文字と枠で見分けられることを見せる */
export const BesideOtherBadges: Story = {
  render: (args) => (
    <div className={classes.box2}>
      <ExternalDocBadge {...args} />
      <WithdrawnBadge />
    </div>
  ),
};
