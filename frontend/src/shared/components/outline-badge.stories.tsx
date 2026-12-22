// 枠線つきの札のストーリー（部品設計『枠線つきの札.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";

import { OutlineBadge } from "@/shared/components/outline-badge";

import classes from "./outline-badge.stories.module.css";

const meta = {
  title: "Shared/OutlineBadge",
  component: OutlineBadge,
  args: { label: "取り下げ" },
} satisfies Meta<typeof OutlineBadge>;

export default meta;

type Story = StoryObj<typeof meta>;

/** アイコンと文字。角の小さい枠 */
export const IconAndText: Story = { args: { label: "取り下げ", icon: "x" } };

/** 文字のみ */
export const TextOnly: Story = { args: { label: "外部の変更" } };

/** アイコンのみの角の札。文字は読み上げと title に残す */
export const IconOnly: Story = { args: { label: "保存待ち", icon: "layers", iconOnly: true } };

/** 画面の文字と読み上げの文字が違う丸い札 */
export const Pill: Story = { args: { label: "コメント 128 件", text: "99+", icon: "bubble", shape: "pill" } };

/** アイコンのみの丸い札。文字のある丸い札と高さがそろう */
export const PillIconOnly: Story = { args: { label: "案を選択済み", icon: "check", iconOnly: true, shape: "pill" } };

/** 枠を持たないアイコン */
export const PlainIconOnly: Story = { args: { label: "変更", icon: "changed", iconOnly: true, shape: "plain" } };

/** 詳細パネルのタイトルの横の大きさ */
export const Medium: Story = { args: { label: "取り下げ", icon: "x", size: "md" } };

/** CSS カスタムプロパティで、枠を破線、高さを 20px、余白を 6px、アイコンを 11px にした札 */
export const CustomProperties: Story = { args: { label: "レビュー中", icon: "edit", className: classes.custom ?? "" } };
