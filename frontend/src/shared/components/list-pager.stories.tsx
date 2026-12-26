// 一覧のページの切り替えのストーリー（先頭・途中・末尾・変更のあるページ・ボードの列の小さい表示・データの量の場面）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { ListPager } from "@/shared/components/list-pager";

const meta = {
  title: "Shared/ListPager",
  component: ListPager,
  args: { label: "資料の一覧", total: 240, page: 2, onChange: fn() },
} satisfies Meta<typeof ListPager>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 途中のページ。前後のどちらにも切り替えられる */
export const Middle: Story = {};

/** 先頭のページ。「前のページ」は押せない */
export const First: Story = { args: { page: 1 } };

/** 末尾のページ。「次のページ」は押せない */
export const Last: Story = { args: { page: 5 } };

/** 差分の表示の間。変更のある項目を含む 1・4 ページの番号にマーカーを付ける */
export const Changed: Story = { args: { changedPages: new Set([1, 4]) } };

/** 変更のある項目を含むページの番号が省かれている。`…` にマーカーを付ける */
export const ChangedOmitted: Story = { args: { total: 1000, page: 2, changedPages: new Set([2, 11]) } };

/** 多い: 1,000 件（20 ページ）の途中。離れた番号は `…` にまとめる */
export const Many: Story = { args: { total: 1000, page: 10 } };

/** 上限を超える: 12,345 件（247 ページ）の途中 */
export const OverLimit: Story = { args: { total: 12_345, page: 123, changedPages: new Set([60, 123, 200]) } };

/** 左のパネルを最も狭めた幅 320px の中。画面の幅が広くても、隣の番号を省き、件数と番号を 2 行に分けてはみ出さない */
export const NarrowArea: Story = {
  args: { label: "スレッドの一覧", narrow: true, total: 1000, page: 10 },
  render: (args) => (
    <div style={{ width: "18.5rem" }}>
      <ListPager {...args} />
    </div>
  ),
};

/** 幅 390px。1,000 件の途中。今のページの隣の番号を省き、件数と番号を 2 行に分けて中央に並べる */
export const Mobile: Story = {
  args: { total: 1000, page: 10 },
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 1 ページに収まる。何も出さない */
export const OnePage: Story = { args: { total: 50, page: 1 } };

/** ボードの状態の列。件数は列の見出しが持つため、番号のみを出す */
export const Compact: Story = { args: { label: "完了の列", compact: true, total: 240, page: 3 }, parameters: { layout: "centered" } };

/** 多い: ボードの状態の列に 1,000 件。列の幅 290px に収まる */
export const CompactMany: Story = {
  args: { label: "完了の列", compact: true, total: 1000, page: 10, changedPages: new Set([4]) },
  render: (args) => (
    <div style={{ width: "min(100%, 18rem)" }}>
      <ListPager {...args} />
    </div>
  ),
};
