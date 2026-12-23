// ツールチップのストーリー
import { ActionIcon } from "@mantine/core";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, waitFor, within } from "storybook/test";

import { Icon, type IconName } from "@/shared/components/icon";
import { TooltipLayer } from "@/shared/components/tooltip-layer";
import { useThemeStore } from "@/shared/stores/theme-store";

import classes from "./tooltip-layer.stories.module.css";

type TipButtonProps = { name: string; icon: IconName; tooltip?: string; unavailable?: boolean };

/** アイコンのみのボタン。`tooltip` を省くと、読み上げの名前と同じ文言を出す */
const TipButton = ({ name, icon, tooltip = name, unavailable = false }: TipButtonProps) => (
  <ActionIcon variant="subtle" aria-label={name} data-tooltip={tooltip} aria-disabled={unavailable || undefined}>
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

/** Tab で `name` のボタンまで移り、`text` のツールチップが画面の中に出ることを確認する */
const focusByTab = async ({ canvasElement, name, text }: { canvasElement: HTMLElement; name: string; text: string }) => {
  const button = within(canvasElement).getByRole("button", { name });
  while (document.activeElement !== button) await userEvent.tab();
  const layer = canvasElement.ownerDocument.querySelector<HTMLElement>("[data-tooltip-layer]");
  await waitFor(async () => { await expect(layer?.textContent).toBe(text); });
  await expect(layer?.matches(":popover-open")).toBe(true);
  const { left, right, top, bottom } = (layer as HTMLElement).getBoundingClientRect();
  await expect(left).toBeGreaterThanOrEqual(0);
  await expect(top).toBeGreaterThanOrEqual(0);
  await expect(right).toBeLessThanOrEqual(window.innerWidth);
  await expect(bottom).toBeLessThanOrEqual(window.innerHeight);
};

const meta = {
  title: "Shared/TooltipLayer",
  component: TooltipLayer,
  render: () => (
    <>
      <Buttons />
      <TooltipLayer />
    </>
  ),
} satisfies Meta<typeof TooltipLayer>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 何も操作していないとき。ツールチップは出ない */
export const Hidden: Story = {};

/** キーボードでフォーカスしたとき。ボタンの下に名前を出す */
export const Focused: Story = { play: ({ canvasElement }) => focusByTab({ canvasElement, name: "列の表示", text: "列の表示" }) };

/** 押せないボタンにフォーカスしたとき。押せない理由を出す */
export const UnavailableReason: Story = { play: ({ canvasElement }) => focusByTab({ canvasElement, name: "前の項目へ戻る", text: "前の項目はありません" }) };

/** 画面の右下の端のボタン。上へ移し、画面の内側へ寄せる */
export const AtScreenEdge: Story = {
  parameters: { layout: "fullscreen" },
  render: () => (
    <div className={classes.edges}>
      <Buttons />
      <Buttons />
      <TooltipLayer />
    </div>
  ),
  play: async ({ canvasElement }) => {
    const buttons = within(canvasElement).getAllByRole("button", { name: "詳細を閉じる" });
    while (document.activeElement !== buttons.at(-1)) await userEvent.tab();
    const layer = canvasElement.ownerDocument.querySelector<HTMLElement>("[data-tooltip-layer]") as HTMLElement;
    await waitFor(async () => { await expect(layer.textContent).toBe("閉じる（Esc）"); });
    await expect(layer.getBoundingClientRect().right).toBeLessThanOrEqual(window.innerWidth);
    await expect(layer.getBoundingClientRect().bottom).toBeLessThanOrEqual(window.innerHeight);
  },
};

/** スクロールする区画の中のボタン。区画の端で切れずに出す */
export const InScroller: Story = {
  render: () => (
    <>
      <div className={classes.scroller}>
        <div className={classes.content}>
          <TipButton name="項目追加" icon="plus" />
        </div>
      </div>
      <TooltipLayer />
    </>
  ),
  play: ({ canvasElement }) => focusByTab({ canvasElement, name: "項目追加", text: "項目追加" }),
};

const LONG_TAG = "requirement-discussion-".repeat(5);

/** 文言が長いとき。幅の上限で折り返す */
export const LongText: Story = {
  render: () => (
    <>
      <TipButton name={`タグ「${LONG_TAG}」の絞り込みを外す`} icon="x" />
      <TooltipLayer />
    </>
  ),
  play: ({ canvasElement }) => focusByTab({ canvasElement, name: `タグ「${LONG_TAG}」の絞り込みを外す`, text: `タグ「${LONG_TAG}」の絞り込みを外す` }),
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
  play: ({ canvasElement }) => focusByTab({ canvasElement, name: "列の表示", text: "列の表示" }),
};
