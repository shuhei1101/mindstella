// 詳細の見出しのタブの切り替えのストーリー（選んだタブ・コメントの件数のバッジ・出すタブの違い）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { DetailTabSwitch } from "@/shared/components/detail-tab-switch";

const meta = {
  title: "Shared/DetailTabSwitch",
  component: DetailTabSwitch,
  args: { tab: "main", onTab: fn(), comments: true, commentCount: 0 },
} satisfies Meta<typeof DetailTabSwitch>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 本文を選んでいる。コメントは 0 件で、バッジを出さない */
export const Main: Story = {};

/** コメントを選んでいる。アイコンの右上の内側に「3」のバッジを重ねる */
export const CommentCount: Story = { args: { tab: "comments", commentCount: 3 } };

/** バッジに出す最大の件数（99 件） */
export const MaxCount: Story = { args: { commentCount: 99 } };

/** 100 件以上。バッジを「99+」にする */
export const OverCount: Story = { args: { commentCount: 100 } };

/** 配る書き出し。コメントのボタンを出さない */
export const WithoutComments: Story = { args: { tab: "related", comments: false } };

/** CLAUDE.md のペイン。関連のボタンを出さない */
export const TwoTabs: Story = { args: { commentCount: 1, keys: ["main", "comments"] } };
