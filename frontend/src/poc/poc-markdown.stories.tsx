// PoC: #3 の比較のストーリー。今の本番の Storybook と PoC の Storybook の両方が同じ本文を描く
import type { Meta, StoryObj } from "@storybook/react-vite";

import { MarkdownBody } from "@/shared/components/markdown-body";
import { BODY_VIEW_DEFAULT } from "@/shared/core/markdown-decorate";

import { POC_MARKDOWN } from "./poc-markdown";

const meta = {
  title: "Poc/MarkdownCompare",
  component: MarkdownBody,
  render: (props) => (
    <div data-testid="poc-body" style={{ width: "min(720px, 100%)", padding: "16px" }}>
      <MarkdownBody {...props} />
    </div>
  ),
  args: { source: POC_MARKDOWN, display: BODY_VIEW_DEFAULT, fold: true },
} satisfies Meta<typeof MarkdownBody>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Fixed: Story = {};
