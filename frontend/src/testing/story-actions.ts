// ストーリーの play で、操作が有効になるまで待って操作する共通の処理
import { expect, userEvent, waitFor, within } from "storybook/test";

import breakpoints from "@/shared/styles/breakpoints.json";

/** ツールチップが出るまでの上限（ミリ秒）。出るまでの待ち 500 ミリ秒の 10 倍 */
const TOOLTIP_TIMEOUT_MS = 5_000;

/** 通知のバーの本文を 1 行に折りたたむ画面の幅 */
const FOLDED_BAND_QUERY = `(width < ${breakpoints.sm})`;

/** `name` のボタンを、押せるようになるまで待って押す。応答を受けるまで `disabled` のボタンは、出た直後に押しても反応しない */
export const clickWhenEnabled = async ({ canvasElement, name }: { canvasElement: HTMLElement; name: string }): Promise<void> => {
  const button = await within(canvasElement).findByRole("button", { name });
  await waitFor(async () => { await expect(button).toBeEnabled(); });
  await userEvent.click(button);
};

/**
 * `target` にポインターを乗せ、`text` のツールチップが出るまで待ち、ツールチップの要素を返却する。
 * ブラウザー自身のポインターのイベントが後から届くと、ツールチップの待ちが取り消されるため、出るまで繰り返し乗せる。乗ったままの場合は、繰り返しても待ちをやり直さない
 */
export const hoverUntilTooltip = async ({ target, text, options }: { target: HTMLElement; text: string; options?: Parameters<typeof userEvent.hover>[1] }): Promise<HTMLElement> => {
  const layer = document.querySelector<HTMLElement>("[data-tooltip-layer]");
  if (layer === null) throw new Error("ツールチップの要素がありません");
  await waitFor(
    async () => {
      await userEvent.hover(target, options);
      await expect(layer.matches(":popover-open")).toBe(true);
      await expect(layer.textContent).toBe(text);
    },
    { timeout: TOOLTIP_TIMEOUT_MS },
  );
  return layer;
};

/** 通知のバーの本文の全文を開く。折りたたまない幅では、開閉のボタンが無いことを確認する */
export const openBandText = async (canvasElement: HTMLElement): Promise<void> => {
  const canvas = within(canvasElement);
  // 折りたたまない幅: 開く操作が無い
  if (!window.matchMedia(FOLDED_BAND_QUERY).matches) {
    await expect(canvas.queryByRole("button", { name: "通知の全文を表示" })).toBeNull();
    return;
  }
  await userEvent.click(await canvas.findByRole("button", { name: "通知の全文を表示" }));
  await expect(await canvas.findByRole("button", { name: "通知を折りたたむ" })).toHaveAttribute("aria-expanded", "true");
};
