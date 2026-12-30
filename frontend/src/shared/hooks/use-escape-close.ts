// Esc を 1 回押すごとに、重なりの一番上にある 1 つのみを閉じる。閉じる処理は、開いているパネルとドロワーが登録する
// 重なった部品どうしの Esc を調停し、キャプチャとバブリングの 2 段階で受けるため、`useShortcut` は使用しない。
// モーダルが先に閉じても「モーダルが無い」と判定しないよう、押した時点の状態で判定する
import { useEffect, useEffectEvent, useLayoutEffect } from "react";

import { escapeStateOf } from "@/shared/core/escape-overlays";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { LEFT_PANEL_WIDTH } from "@/shared/stores/panel-width-store";
import { isTextEntry } from "@/shared/stores/refresh-hold-store";

/** Esc で閉じるレイヤー（絞り込みのドロワー・左のパネル・右のパネル） */
export type EscapeLayer = "drawer" | "left" | "right";

/** 左右のパネルの重なり */
type PanelStacking = {
  /** 詳細パネルを、幅によらず左のパネルより前に出しているか */
  raised: boolean;
  /** 右のパネルがグレーアウトの下にならず、左のパネルと重なり順を競うか */
  overlapsLeft: boolean;
  /** 右のパネルとして、Esc で閉じないルールのペインを描いているか */
  ruleShown: boolean;
};

/** 開いているレイヤーを閉じる処理 */
const layers = new Map<EscapeLayer, () => void>();

/** 日本語の変換中のキーに付く番号（`isComposing` が偽で届くブラウザがある） */
const COMPOSING_KEY_CODE = 229;

/** 選んだ箇所のコメントの入口 */
const ENTRY = "[data-selection-entry]";
/** mdmark の入口。閉じても要素が残るため、文字を選択していて、表示している間のみ入口とみなす */
const MDMARK_ENTRY = ".mdmark-comment-add:not([hidden]),.mdmark-selection-actions:not([hidden])";
/** 入口を閉じた後にフォーカスを受ける、本文のスクロール領域 */
const SELECTION_SCOPE = "[data-selection-scope]";

const hasSelectionEntry = (): boolean => {
  if (document.querySelector(ENTRY) !== null) return true;
  return window.getSelection()?.isCollapsed === false && document.querySelector(MDMARK_ENTRY) !== null;
};

/** 文字の選択を解除して入口を閉じる。選択が残っていると、キーを離したときに入口が再び出る */
const closeSelectionEntry = (): void => {
  const entry = document.activeElement?.closest(`${ENTRY},${MDMARK_ENTRY}`) ?? null;
  if (entry !== null) {
    const scope = entry.closest<HTMLElement>(SELECTION_SCOPE) ?? [...document.querySelectorAll<HTMLElement>(SELECTION_SCOPE)].at(-1);
    scope?.focus({ preventScroll: true });
  }
  window.getSelection()?.removeAllRanges();
};

/** 左右を両方開いているときに、手前に出ている側 */
const frontSide = ({ raised, overlapsLeft }: Pick<PanelStacking, "raised" | "overlapsLeft">): "left" | "right" => {
  if (!overlapsLeft) return "left";
  if (window.innerWidth < LEFT_PANEL_WIDTH.resizableFrom) return raised ? "right" : "left";
  return usePanelFrontStore.getState().front === "left" ? "left" : "right";
};

/** 重なりの一番上にある 1 つを閉じたか、入力欄からフォーカスを外したか */
const closeTopLayer = (stacking: PanelStacking): boolean => {
  const drawer = layers.get("drawer");
  if (drawer !== undefined) {
    drawer();
    return true;
  }
  const active = document.activeElement;
  if (active instanceof HTMLElement && isTextEntry(active)) {
    active.blur();
    return true;
  }
  // 左のパネルから開いたルールのペインが手前にある間は、後ろの左のパネルを閉じない
  if (stacking.ruleShown && stacking.raised && frontSide(stacking) === "right") return false;
  const left = layers.get("left");
  const right = layers.get("right");
  const close = left !== undefined && right !== undefined && frontSide(stacking) === "right" ? right : (left ?? right);
  close?.();
  return close !== undefined;
};

/** 描いている間、Esc で `layer` を閉じる処理を登録する */
export const useEscapeLayer = ({ layer, onEscape }: { layer: EscapeLayer; onEscape: () => void }): void => {
  const close = useEffectEvent(onEscape);
  useEffect(() => {
    const handler = (): void => { close(); };
    layers.set(layer, handler);
    return () => {
      if (layers.get(layer) === handler) layers.delete(layer);
    };
  }, [layer]);
};

/** 画面全体の Esc を受ける。外枠が 1 回のみ呼ぶ */
export const useEscapeClose = (stacking: PanelStacking): void => {
  const closeTop = useEffectEvent(() => closeTopLayer(stacking));
  // 直接開いた全画面のモーダル（`useEffect` で登録する）より先に受けるため、`useLayoutEffect` で登録する
  useLayoutEffect(() => {
    // 押した時点で、手前の部品かモーダルが受ける Esc
    let delegated: Event | null = null;
    const onCapture = (event: KeyboardEvent): void => {
      if (event.key !== "Escape") return;
      // eslint-disable-next-line @typescript-eslint/no-deprecated -- 変換中の Esc が isComposing: false で届くブラウザは、keyCode でのみ判定できる
      if (event.isComposing || event.keyCode === COMPOSING_KEY_CODE) {
        event.stopImmediatePropagation();
        return;
      }
      // 書き換えの入力欄は、自分で書き換えを捨てる
      if (event.target instanceof Element && event.target.getAttribute("data-mantine-stop-propagation") === "true") return;
      const { overlay, modal } = escapeStateOf(event);
      if (!overlay && hasSelectionEntry()) {
        closeSelectionEntry();
        event.preventDefault();
        event.stopImmediatePropagation();
        return;
      }
      if (overlay || modal !== null) delegated = event;
    };
    const onBubble = (event: KeyboardEvent): void => {
      if (event.key !== "Escape" || event.defaultPrevented || delegated === event) return;
      if (closeTop()) event.preventDefault();
    };
    window.addEventListener("keydown", onCapture, true);
    document.addEventListener("keydown", onBubble);
    return () => {
      window.removeEventListener("keydown", onCapture, true);
      document.removeEventListener("keydown", onBubble);
    };
  }, []);
};
