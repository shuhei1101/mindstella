// 画面全体で 1 つのツールチップ。`data-tooltip` を持つ要素のホバーとキーボードのフォーカスを文書で受け、文言を最前面のレイヤーに出す
import { useEffect, useRef } from "react";

import classes from "./tooltip-layer.module.css";

/** 文言を持つ属性 */
const TOOLTIP_ATTR = "data-tooltip";

/** ポインターを乗せてから出すまでのミリ秒。並んだボタンの上を通り過ぎるだけでは出さない */
const HOVER_DELAY_MS = 500;

/** 画面の端との間に空ける幅 */
const SCREEN_EDGE = 8;

const anchorOf = (target: EventTarget | null): HTMLElement | null => (target instanceof Element ? target.closest<HTMLElement>(`[${TOOLTIP_ATTR}]`) : null);

/** ボタンの下の中央に配置する。下に収まらなければ上へ移し、左右は画面の端の内側へ寄せる */
const place = ({ layer, anchor }: { layer: HTMLElement; anchor: HTMLElement }): void => {
  const button = anchor.getBoundingClientRect();
  const { width, height } = layer.getBoundingClientRect();
  const { clientWidth, clientHeight } = document.documentElement;
  const below = button.bottom + height <= clientHeight;
  const left = Math.max(SCREEN_EDGE, Math.min(button.left + button.width / 2 - width / 2, clientWidth - SCREEN_EDGE - width));
  layer.style.left = `${String(left)}px`;
  layer.style.top = `${String(below ? button.bottom : button.top - height)}px`;
};

/** ボタンが見えているか。スクロールする区画の外へ出たボタンは、その位置に別の要素がある */
const isVisible = ({ layer, anchor }: { layer: HTMLElement; anchor: HTMLElement }): boolean => {
  const { left, top, width, height } = anchor.getBoundingClientRect();
  const hit = document.elementFromPoint(left + width / 2, top + height / 2);
  return hit !== null && (anchor.contains(hit) || layer.contains(hit));
};

/** 文書のホバー・フォーカス・Esc を受け始め、受け取りを終える関数を返却する */
const watchTooltips = ({ layer, text }: { layer: HTMLElement; text: HTMLElement }): (() => void) => {
  let shown: HTMLElement | null = null;
  let timer: number | undefined;
  const hide = (): void => {
    window.clearTimeout(timer);
    if (shown === null) return;
    shown = null;
    layer.hidePopover();
  };
  const show = (anchor: HTMLElement): void => {
    const label = anchor.getAttribute(TOOLTIP_ATTR) ?? "";
    hide();
    if (label === "") return;
    shown = anchor;
    text.textContent = label;
    layer.showPopover();
    place({ layer, anchor });
  };
  const controller = new AbortController();
  const options = { capture: true, signal: controller.signal };
  document.addEventListener(
    "pointerover",
    (event) => {
      // 指の操作では出さない
      if (event.pointerType !== "mouse") return;
      if (event.target instanceof Node && layer.contains(event.target)) return;
      const anchor = anchorOf(event.target);
      if (anchor !== null && anchor === shown) return;
      window.clearTimeout(timer);
      // フォーカスで出したツールチップは、ポインターを別のボタンに乗せるまで残す
      if (shown?.matches(":focus-visible") !== true) hide();
      if (anchor !== null) timer = window.setTimeout(() => { show(anchor); }, HOVER_DELAY_MS);
    },
    options,
  );
  document.addEventListener("pointerdown", hide, options);
  document.addEventListener(
    "focusin",
    (event) => {
      const anchor = anchorOf(event.target);
      if (anchor?.matches(":focus-visible") === true) show(anchor);
      else hide();
    },
    options,
  );
  document.addEventListener("focusout", hide, options);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") hide(); }, options);
  // フォーカスを移すとスクロールする区画が動くため、消さずにボタンを追う
  document.addEventListener(
    "scroll",
    () => {
      if (shown === null) return;
      if (isVisible({ layer, anchor: shown })) place({ layer, anchor: shown });
      else hide();
    },
    options,
  );
  window.addEventListener("resize", hide, options);
  return () => {
    hide();
    controller.abort();
  };
};

export const TooltipLayer = () => {
  const layer = useRef<HTMLDivElement>(null);
  const text = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (layer.current === null || text.current === null) return undefined;
    return watchTooltips({ layer: layer.current, text: text.current });
  }, []);
  // 読み上げはボタンの名前が持つため、ツールチップは読み上げから除外する
  return (
    <div ref={layer} popover="manual" aria-hidden="true" data-tooltip-layer className={classes.layer}>
      <span ref={text} className={classes.text} />
    </div>
  );
};
