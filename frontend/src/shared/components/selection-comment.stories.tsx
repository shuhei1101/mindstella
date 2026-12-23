// 選んだ箇所のコメントの起点のストーリー（部品設計『選んだ箇所のコメントの起点.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, screen, userEvent, waitFor } from "storybook/test";

import { SelectionComment } from "@/shared/components/selection-comment";

/** 画面の中ほどの、選んだ範囲の矩形（1 行） */
const middle = new DOMRect(120, 160, 220, 22);

/** `name` のボタンへマウスを乗せ、同じ名前のツールチップが画面の端から 8px の内側に出ることを確認する */
const hoverButton = async (name: string): Promise<void> => {
  await userEvent.hover(screen.getByRole("button", { name }));
  const layer = document.querySelector<HTMLElement>("[data-tooltip-layer]");
  if (layer === null) throw new Error("ツールチップの要素がありません");
  await waitFor(async () => {
    await expect(layer.matches(":popover-open")).toBe(true);
    await expect(layer.textContent).toBe(name);
  });
  const { left, right } = layer.getBoundingClientRect();
  await expect(left).toBeGreaterThanOrEqual(8);
  await expect(right).toBeLessThanOrEqual(document.documentElement.clientWidth - 8);
};

const hoverComment = (): Promise<void> => hoverButton("選んだ箇所にコメント");

/** Tab で `name` のボタンまで移る */
const tabTo = async (name: string): Promise<void> => {
  const button = screen.getByRole("button", { name });
  while (document.activeElement !== button) await userEvent.tab();
};

const meta = {
  title: "Shared/SelectionComment",
  component: SelectionComment,
  // 画面の大きさと、画面いっぱいの本文のスクロール領域は、描くときの画面の幅で決める
  render: (args) => <SelectionComment {...args} area={{ viewport: { width: window.innerWidth, height: window.innerHeight }, scroller: new DOMRect(0, 0, window.innerWidth, window.innerHeight) }} />,
  args: { anchor: { first: middle, last: middle }, area: { viewport: { width: 1000, height: 800 }, scroller: new DOMRect(0, 0, 1000, 800) }, onOpen: fn(), onClose: fn() },
} satisfies Meta<typeof SelectionComment>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 選んだ範囲の始まりの上に出す。幅と高さ 32px の丸にマーカーだけ。左端を選んだ範囲の始まりの左端に合わせる。面は不透明 */
export const Above: Story = {};

/** ホバー。面の色を変え、名前「選んだ箇所にコメント」のツールチップを選んだ範囲と反対の側（起点の上）に出す */
export const Hover: Story = { play: hoverComment };

/** キーボードのフォーカス。マーカーの色の輪で、ホバーと見分ける。ホバーと同じ名前のツールチップを出す */
export const Focus: Story = {
  play: () => tabTo("選んだ箇所にコメント"),
};

/** 上に収まらない（選んだ範囲の始まりが画面の上端の近く）。選んだ範囲の末尾の下に出し、末尾の行の左端に合わせる。ツールチップは起点の下に出す */
export const Below: Story = { args: { anchor: { first: new DOMRect(120, 20, 220, 22), last: new DOMRect(120, 50, 160, 22) } }, play: hoverComment };

/** 幅 390px で選んだ範囲が画面の端に寄る。起点を画面の端から 8px の内側に収める。ツールチップも画面の端から 8px の内側に収める */
export const Narrow: Story = {
  args: { anchor: { first: new DOMRect(370, 160, 10, 22), last: new DOMRect(370, 190, 10, 22) } },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
  play: hoverComment,
};

/** 検索のボタンを並べる（`onSearch` を指定した）。コメントのボタンの右に 4px 空けて、虫眼鏡のアイコンだけの丸いボタンを置く。2 つの丸の左端を選んだ範囲の始まりの左端に合わせる */
export const WithSearch: Story = { args: { onSearch: fn() } };

/** 検索のボタンのホバー。名前「選んだ文字列で検索」のツールチップを、コメントのボタンと同じ側（起点の上）に出す */
export const WithSearchHover: Story = { args: { onSearch: fn() }, play: () => hoverButton("選んだ文字列で検索") };

/** 検索のボタンのキーボードのフォーカス。Tab でコメントのボタンから検索のボタンへ移り、マーカーの色の輪とツールチップを出す */
export const WithSearchFocus: Story = {
  args: { onSearch: fn() },
  play: () => tabTo("選んだ文字列で検索"),
};

/** 検索のボタンを並べて、上に収まらない。2 つの丸を選んだ範囲の末尾の下に出し、ツールチップは丸の下に出す */
export const WithSearchBelow: Story = { args: { onSearch: fn(), anchor: { first: new DOMRect(120, 20, 220, 22), last: new DOMRect(120, 50, 160, 22) } } };

/** 検索のボタンを並べて、幅 390px で選んだ範囲が右端に寄る。2 つの丸の幅（68px）を含めて画面の端から 8px の内側に収め、ツールチップも画面の端から 8px の内側に収める */
export const WithSearchNarrow: Story = { ...Narrow, args: { ...Narrow.args, onSearch: fn() } };
