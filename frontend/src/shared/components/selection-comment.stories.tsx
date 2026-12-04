// 選んだ箇所のコメントの起点のストーリー（部品設計『選んだ箇所のコメントの起点.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { SelectionComment } from "@/shared/components/selection-comment";

/** 画面の中ほどの、選んだ範囲の矩形（1 行） */
const middle = new DOMRect(120, 160, 220, 22);

const meta = {
  title: "Shared/SelectionComment",
  component: SelectionComment,
  // 画面の大きさと、画面いっぱいの本文のスクロール領域は、描くときの画面の幅で決める
  render: (args) => <SelectionComment {...args} area={{ viewport: { width: window.innerWidth, height: window.innerHeight }, scroller: new DOMRect(0, 0, window.innerWidth, window.innerHeight) }} />,
  args: { anchor: { first: middle, last: middle }, area: { viewport: { width: 1000, height: 800 }, scroller: new DOMRect(0, 0, 1000, 800) }, onOpen: fn(), onClose: fn() },
} satisfies Meta<typeof SelectionComment>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 選んだ範囲の始まりの上に出す。幅と高さ 32px の丸にマーカーだけ。左端を選んだ範囲の始まりの左端に統一する。面は不透明 */
export const Above: Story = {};

/** ホバー。面の色を変え、名前「選んだ箇所にコメント」のツールチップを選んだ範囲と反対の側（起点の上）に出す。起点とツールチップの間を透明な領域でつなぎ、ツールチップへポインターを動かしても削除しない（起点へマウスを乗せて確認する） */
export const Hover: Story = {};

/** キーボードのフォーカス。マーカーの色の輪で、ホバーと見分ける。ホバーと同じ名前のツールチップを出す */
export const Focus: Story = {
  play: ({ canvasElement }) => {
    canvasElement.querySelector<HTMLElement>("button")?.focus({ focusVisible: true });
  },
};

/** 上に収まらない（選んだ範囲の始まりが画面の上端の近く）。選んだ範囲の終了の下に出し、終了の行の左端に統一する。ツールチップは起点の下に出す */
export const Below: Story = { args: { anchor: { first: new DOMRect(120, 20, 220, 22), last: new DOMRect(120, 50, 160, 22) } } };

/** 幅 390px で選んだ範囲が画面の端に寄る。起点を画面の端から 8px の内側に収める。画面の右半分に出した起点は、ツールチップを起点の右端に統一して画面の外へはみ出さない */
export const Narrow: Story = {
  args: { anchor: { first: new DOMRect(370, 160, 10, 22), last: new DOMRect(370, 190, 10, 22) } },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 検索のボタンを並べる（`onSearch` を指定した）。コメントのボタンの右に 4px 空けて、虫眼鏡のアイコンだけの丸いボタンを置く。2 つの丸の左端を選んだ範囲の始まりの左端に統一する */
export const WithSearch: Story = { args: { onSearch: fn() } };

/** 検索のボタンのホバー。名前「選んだ文字列で検索」のツールチップを、コメントのボタンと同じ側（起点の上）に出す（検索のボタンへマウスを乗せて確認する） */
export const WithSearchHover: Story = { args: { onSearch: fn() } };

/** 検索のボタンのキーボードのフォーカス。Tab でコメントのボタンから検索のボタンへ移り、マーカーの色の輪とツールチップを出す */
export const WithSearchFocus: Story = {
  args: { onSearch: fn() },
  play: ({ canvasElement }) => {
    canvasElement.querySelector<HTMLElement>('button[aria-label="選んだ文字列で検索"]')?.focus({ focusVisible: true });
  },
};

/** 検索のボタンを並べて、上に収まらない。2 つの丸を選んだ範囲の終了の下に出し、ツールチップは丸の下に出す */
export const WithSearchBelow: Story = { args: { onSearch: fn(), anchor: { first: new DOMRect(120, 20, 220, 22), last: new DOMRect(120, 50, 160, 22) } } };

/** 検索のボタンを並べて、幅 390px で選んだ範囲が右端に寄る。2 つの丸の幅（68px）を含めて画面の端から 8px の内側に収め、ツールチップを丸の右端に統一する */
export const WithSearchNarrow: Story = { ...Narrow, args: { ...Narrow.args, onSearch: fn() } };
