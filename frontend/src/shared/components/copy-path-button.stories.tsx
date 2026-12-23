// パスのコピーのボタンのストーリー（部品設計『パスのコピーのボタン』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, within } from "storybook/test";

import { CopyPathButton } from "@/shared/components/copy-path-button";

import classes from "./copy-path-button.stories.module.css";

/** navigator.clipboard の書き込みを差し替える */
const stubWriteText = (writeText: (text: string) => Promise<void>): void => {
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
};

const LONG_PATH = `/home/user/projects/${"long-folder-name/".repeat(12)}.mindstella/docs/A-128.mark.md`;

const meta = {
  title: "Shared/CopyPathButton",
  component: CopyPathButton,
  args: { path: "/home/user/ws/.mindstella/docs/A-1.mark.md", label: "パスをコピー" },
  decorators: [
    (Story) => (
      <div className={classes.box}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof CopyPathButton>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 待機。コピーのアイコンを出し、title は label */
export const Idle: Story = {};

/** コピーできた。アイコンをチェックに替え、title を「コピーしました」にする */
export const Copied: Story = {
  beforeEach: () => {
    stubWriteText(() => Promise.resolve());
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const button = canvas.getByRole("button", { name: "パスをコピー" });
    await userEvent.click(button);
    await expect(button).toHaveAttribute("data-tooltip", "コピーしました");
  },
};

/** クリップボードへの書き込みを拒否する */
const denyWriteText = (): void => {
  stubWriteText(() => Promise.reject(new DOMException("denied", "NotAllowedError")));
};

/** コピーのボタンを押し、失敗の表示を確認する */
const playFailed: NonNullable<Story["play"]> = async ({ canvasElement }) => {
  const canvas = within(canvasElement);
  await userEvent.click(canvas.getByRole("button", { name: "パスをコピー" }));
  const body = within(canvasElement.ownerDocument.body);
  await expect(await body.findByRole("alert")).toHaveTextContent("パスをコピーできませんでした。下のパスを選んでコピーしてください。");
};

/** コピーできなかった。ボタンの下に、選んだ状態のパスをポップオーバーで出す */
export const Failed: Story = { beforeEach: denyWriteText, play: playFailed };

/** 長いパスで書き込めなかった。入力欄の中で横にスクロールし、ポップオーバーは画面の幅を超えない */
export const FailedLongPath: Story = {
  args: { path: LONG_PATH },
  beforeEach: denyWriteText,
  play: playFailed,
};

/** キーボードで移った。フォーカスの輪を出す */
export const Focused: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.tab();
    await expect(canvas.getByRole("button", { name: "パスをコピー" })).toHaveFocus();
  },
};
