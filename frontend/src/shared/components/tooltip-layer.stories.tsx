// ツールチップのストーリー（部品設計『ボタンのツールチップ.tsx』の状態）。ツールチップの要素は preview が 1 つ配置する
import { ActionIcon, Button } from "@mantine/core";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { expect, screen, userEvent, waitFor, within } from "storybook/test";

import { Icon, type IconName } from "@/shared/components/icon";
import { ModalFrame } from "@/shared/components/modal-frame";
import { TooltipLayer } from "@/shared/components/tooltip-layer";
import { useThemeStore } from "@/shared/stores/theme-store";
import { hoverUntilTooltip } from "@/testing/story-actions";

import classes from "./tooltip-layer.stories.module.css";

type TipButtonProps = { name: string; icon: IconName; tooltip?: string; side?: "top"; unavailable?: boolean; disabled?: boolean };

/** アイコンのみのボタン。`tooltip` を省くと、読み上げの名前と同じ文言を出す */
const TipButton = ({ name, icon, tooltip = name, side, unavailable = false, disabled = false }: TipButtonProps) => (
  <ActionIcon variant="subtle" aria-label={name} data-tooltip={tooltip} data-tooltip-side={side} aria-disabled={unavailable || undefined} disabled={disabled}>
    <Icon name={icon} />
  </ActionIcon>
);

const Buttons = () => (
  <div className={classes.row}>
    <TipButton name="列の表示" icon="cols" />
    <TipButton name="前の項目へ戻る" icon="back" tooltip="前の項目はありません" unavailable />
    <TipButton name="詳細を閉じる" icon="x" tooltip="閉じる（Esc）" />
  </div>
);

/** 押すと文言が変わるボタン */
const ToggleButton = () => {
  const [on, setOn] = useState(false);
  return (
    <ActionIcon variant="subtle" aria-label="お気に入り" aria-pressed={on} data-tooltip={on ? "お気に入りを解除" : "お気に入りに登録"} onClick={() => { setOn(!on); }}>
      <Icon name="star" />
    </ActionIcon>
  );
};

/** ボタンで開くモーダルと、背面のほかのボタン */
const ModalHost = () => {
  const [opened, setOpened] = useState(false);
  return (
    <main className={classes.row}>
      <Button data-tooltip="モーダルを開く" onClick={() => { setOpened(true); }}>開く</Button>
      <TipButton name="列の表示" icon="cols" />
      {opened ? (
        <ModalFrame title="変更履歴" closeLabel="変更履歴を閉じる" onClose={() => { setOpened(false); }}>
          <TipButton name="原文をコピー" icon="copy" />
        </ModalFrame>
      ) : null}
    </main>
  );
};

const layerOf = (): HTMLElement => {
  const layer = document.querySelector<HTMLElement>("[data-tooltip-layer]");
  if (layer === null) throw new Error("ツールチップの要素がありません");
  return layer;
};

/** `text` のツールチップが画面の中に出ることを確認する */
const expectShown = async (text: string): Promise<void> => {
  const layer = layerOf();
  await waitFor(async () => {
    await expect(layer.matches(":popover-open")).toBe(true);
    await expect(layer.textContent).toBe(text);
  });
  const { left, right, top, bottom } = layer.getBoundingClientRect();
  await expect(left).toBeGreaterThanOrEqual(0);
  await expect(top).toBeGreaterThanOrEqual(0);
  await expect(right).toBeLessThanOrEqual(window.innerWidth);
  await expect(bottom).toBeLessThanOrEqual(window.innerHeight);
};

/** Tab で `button` まで移り、`text` のツールチップが出ることを確認する */
const focusByTab = async ({ button, text }: { button: HTMLElement | undefined; text: string }): Promise<void> => {
  while (document.activeElement !== button) await userEvent.tab();
  await expectShown(text);
};

const buttonOf = ({ canvasElement, name }: { canvasElement: HTMLElement; name: string }): HTMLElement => within(canvasElement).getByRole("button", { name });

const meta = {
  title: "Shared/TooltipLayer",
  component: TooltipLayer,
  render: () => <Buttons />,
} satisfies Meta<typeof TooltipLayer>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 何も操作していないとき。ツールチップは出ない */
export const Hidden: Story = {};

/** マウスのポインターを乗せて 500 ミリ秒が経過したとき */
export const Hovered: Story = {
  play: async ({ canvasElement }) => {
    await hoverUntilTooltip({ target: buttonOf({ canvasElement, name: "列の表示" }), text: "列の表示" });
    await expectShown("列の表示");
  },
};

/** キーボードでフォーカスしたとき。ボタンの下に名前を出す */
export const Focused: Story = { play: ({ canvasElement }) => focusByTab({ button: buttonOf({ canvasElement, name: "列の表示" }), text: "列の表示" }) };

/** 押せないボタンにフォーカスしたとき。押せない理由を出す */
export const UnavailableReason: Story = { play: ({ canvasElement }) => focusByTab({ button: buttonOf({ canvasElement, name: "前の項目へ戻る" }), text: "前の項目はありません" }) };

/** フォーカスを受けないボタンにポインターを乗せたとき */
export const DisabledHovered: Story = {
  render: () => <TipButton name="1 行目を上へ移動" icon="up" disabled />,
  play: async ({ canvasElement }) => {
    await hoverUntilTooltip({ target: buttonOf({ canvasElement, name: "1 行目を上へ移動" }), text: "1 行目を上へ移動", options: { pointerEventsCheck: 0 } });
    await expectShown("1 行目を上へ移動");
  },
};

/** 出したまま文言が変わったとき。変わった後の文言に替え、位置を合わせ直す */
export const TextChanged: Story = {
  render: () => <ToggleButton />,
  play: async ({ canvasElement }) => {
    await focusByTab({ button: buttonOf({ canvasElement, name: "お気に入り" }), text: "お気に入りに登録" });
    await userEvent.keyboard("{Enter}");
    await expectShown("お気に入りを解除");
  },
};

/** 上に出す指定をしたとき */
export const Above: Story = {
  render: () => <TipButton name="選んだ箇所にコメント" icon="comment" side="top" />,
  parameters: { layout: "centered" },
  play: ({ canvasElement }) => focusByTab({ button: buttonOf({ canvasElement, name: "選んだ箇所にコメント" }), text: "選んだ箇所にコメント" }),
};

/** 画面の右下の端のボタン。上へ移し、画面の内側へ寄せる */
export const AtScreenEdge: Story = {
  parameters: { layout: "fullscreen" },
  render: () => (
    <div className={classes.edges}>
      <Buttons />
      <Buttons />
    </div>
  ),
  play: ({ canvasElement }) => focusByTab({ button: within(canvasElement).getAllByRole("button", { name: "詳細を閉じる" }).at(-1), text: "閉じる（Esc）" }),
};

/** スクロールする区画の中のボタン。区画の端で切れずに出す */
export const InScroller: Story = {
  render: () => (
    <div className={classes.scroller}>
      <div className={classes.content}>
        <TipButton name="項目追加" icon="plus" />
      </div>
    </div>
  ),
  play: ({ canvasElement }) => focusByTab({ button: buttonOf({ canvasElement, name: "項目追加" }), text: "項目追加" }),
};

const LONG_NAME = `タグ「${"requirement-discussion-".repeat(5)}」の絞り込みを外す`;

/** 文言が長いとき。幅の上限で折り返す */
export const LongText: Story = {
  render: () => <TipButton name={LONG_NAME} icon="x" />,
  play: ({ canvasElement }) => focusByTab({ button: buttonOf({ canvasElement, name: LONG_NAME }), text: LONG_NAME }),
};

/** ダーク。面と文字の色を入れ替える */
export const Dark: Story = {
  beforeEach: () => {
    const before = useThemeStore.getState().theme;
    document.documentElement.dataset["theme"] = "dark";
    useThemeStore.setState({ theme: "dark" });
    return () => {
      document.documentElement.dataset["theme"] = before;
      useThemeStore.setState({ theme: before });
    };
  },
  play: ({ canvasElement }) => focusByTab({ button: buttonOf({ canvasElement, name: "列の表示" }), text: "列の表示" }),
};

/** モーダルの中のボタン。モーダルの手前に出し、ツールチップへ移しても残る */
export const InModal: Story = {
  render: () => <ModalHost />,
  play: async ({ canvasElement }) => {
    await userEvent.click(buttonOf({ canvasElement, name: "開く" }));
    const dialog = await screen.findByRole("dialog", { name: "変更履歴" });
    await hoverUntilTooltip({ target: within(dialog).getByRole("button", { name: "原文をコピー" }), text: "原文をコピー" });
    await expectShown("原文をコピー");
    await userEvent.hover(layerOf());
    await expectShown("原文をコピー");
  },
};

/** Esc でモーダルを閉じ、フォーカスが開いたボタンへ戻ったとき。ツールチップを出さない */
export const FocusReturnedByEscape: Story = {
  render: () => <ModalHost />,
  play: async ({ canvasElement }) => {
    const opener = buttonOf({ canvasElement, name: "開く" });
    await userEvent.click(opener);
    await screen.findByRole("dialog", { name: "変更履歴" });
    await userEvent.keyboard("{Escape}");
    await waitFor(async () => { await expect(opener).toHaveFocus(); });
    await expect(layerOf().matches(":popover-open")).toBe(false);
  },
};
