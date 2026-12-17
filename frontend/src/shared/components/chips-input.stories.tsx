// チップの入力のストーリー（部品設計『チップの入力.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { ChipsInput } from "@/shared/components/chips-input";

import classes from "./chips-input.stories.module.css";

const meta = {
  title: "Shared/ChipsInput",
  component: ChipsInput,
  args: { controlId: "chips", name: "タグ", hint: "タグを入れる", values: [], onChange: fn() },
} satisfies Meta<typeof ChipsInput>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 参照の ID を等幅の文字のチップで並べる。主題のトグルを持たない */
export const Default: Story = { args: { name: "依存先", hint: "ID を入れる", values: ["D-1", "T-3"], monospace: true } };

/** 項目のタグ。主題のタグ 1 つ（トグルが押した状態の二重丸）と、主題でないタグ 2 つ（押していない状態の輪） */
export const MainToggle: Story = {
  args: { values: [{ name: "画面", main: true }, { name: "記録の形" }, { name: "通知" }], mainToggle: true, suggestions: ["画面", "記録の形", "通知", "タスク"] },
};

/** 削除を溜めた項目のタグ。入力欄・除外するボタン・主題のトグルを押せない */
export const MainToggleDisabled: Story = { args: { values: [{ name: "画面", main: true }, { name: "記録の形" }], mainToggle: true, disabled: true } };

/** 幅 320px で長い名前の主題のタグを並べる。収まらないチップは次の行へ回し、トグルは名前と同じ行に残す */
export const MainToggleLongNarrow: Story = {
  args: { values: [{ name: "すべての画面の絞り込みとドロワーの並び", main: true }, { name: "ゴールと設定" }], mainToggle: true },
  render: (args) => (
    <div className={classes.box}>
      <ChipsInput {...args} />
    </div>
  ),
};

/** `validate` が誤りを返却した。入れた値を入力欄に残し、直下に誤りの文を出して、入力欄のブロックを失敗の色にする */
export const Error: Story = {
  args: {
    name: "前提",
    hint: "ID を入れる",
    values: ["D-1"],
    monospace: true,
    validate: (value) => (value === "D-99" ? { error: "D-99 が見つかりません。ID を確認してください。" } : { value }),
  },
  play: async ({ canvas, userEvent }) => {
    await userEvent.type(canvas.getByRole("combobox"), "D-99{Enter}");
  },
};
