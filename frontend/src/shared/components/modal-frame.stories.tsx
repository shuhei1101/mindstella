// モーダルの土台のストーリー（部品設計『モーダルの土台.tsx』の状態）
import { Button } from "@mantine/core";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { ModalFrame } from "@/shared/components/modal-frame";

import classes from "./modal-frame.stories.module.css";

const meta = {
  title: "Shared/ModalFrame",
  component: ModalFrame,
  // モーダルは文書の末尾に描くので、ストーリーの根に入れ物を配置する
  decorators: [
    (Story) => (
      <div>
        <Story />
      </div>
    ),
  ],
  args: { title: "変更履歴", onClose: fn(), children: <p>モーダルの中身</p> },
} satisfies Meta<typeof ModalFrame>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 見出しと中身。閉じるボタンを出さない */
export const WithTitle: Story = { args: { title: "ワークスペースの既定を書き換えますか" } };

/** 見出しの行の右端に閉じるボタンを出し、行の下に区切りの線を引く */
export const WithCloseButton: Story = { args: { closeLabel: "変更履歴を閉じる" } };

/** 見出しを読み上げにのみ残し、開いたら見出しへフォーカスを移す */
export const TitleHidden: Story = { args: { title: "図の拡大", titleHidden: true, focusTitle: true } };

/** 幅 390px。contentClassName で幅を指定すると、左右に余白を保つ */
export const Narrow: Story = {
  args: { title: "録音を取り消しますか", description: "話した内容は文字起こしせずに破棄します。", contentClassName: classes.narrow ?? "", children: <Button color="red">録音を取り消す</Button> },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 見出しの下に説明を出し、その下にボタンを並べる。読み上げの説明は description のみ */
export const WithDescription: Story = {
  args: { title: "録音を取り消しますか", description: "話した内容は文字起こしせずに破棄します。", children: <Button color="red">録音を取り消す</Button> },
};
