// 絶対パスのストーリー（折り返しと、ファイル名の強調）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { PathText } from "@/shared/components/path-text";

const meta = {
  title: "Shared/PathText",
  component: PathText,
  args: { path: "/home/u/.local/share/aituber/workspaces/video_creation/CLAUDE.md" },
} satisfies Meta<typeof PathText>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Default: Story = {};

/** ファイル名を太字にする */
export const EmphasizedName: Story = { args: { emphasizeName: true } };

/** 切れ目の無い長いフォルダの名前が続く。枠の中で折り返し、全文を出す */
export const LongText: Story = { args: { emphasizeName: true, path: `/home/u/${`${"very-long-folder-name-without-any-breaks-".repeat(6)}/`.repeat(12)}CLAUDE.md` } };
