// 画面全体で 1 つのツールチップの要素を body の直下に描き、`data-tooltip` を持つ要素のホバーとキーボードのフォーカスで出す
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

import { watchTooltips } from "@/shared/core/tooltips";

import classes from "./tooltip-layer.module.css";

export const TooltipLayer = () => {
  const layer = useRef<HTMLDivElement>(null);
  const text = useRef<HTMLSpanElement>(null);
  // 『app』が `useLayoutEffect` で始める Esc の記録より後に、モーダルの処理より先に登録する
  useEffect(() => {
    if (layer.current === null || text.current === null) return undefined;
    return watchTooltips({ layer: layer.current, text: text.current });
  }, []);
  // 読み上げはボタンの名前が持つため除外する。モーダルの背面の inert も、aria-hidden を持つ要素には付かない
  return createPortal(
    <div ref={layer} popover="manual" aria-hidden="true" data-tooltip-layer className={classes.layer}>
      <span ref={text} className={classes.text} />
    </div>,
    document.body,
  );
};
