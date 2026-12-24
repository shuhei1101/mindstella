// コメントの一覧・保存待ちのパネル・表示の設定が共有する左のパネルの外側の要素。幅と、指定したときは右端の幅の区切りを持つ
import { useEffect, type ComponentPropsWithoutRef, type ReactNode } from "react";

import { clampWidth, PanelResizer } from "@/shared/components/panel-resizer";
import { openerButton, type OpenerName } from "@/shared/core/focus-targets";
import { useFocusReturn } from "@/shared/hooks/use-focus-return";
import { useViewportWidth } from "@/shared/hooks/use-viewport-width";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { currentLeftWidth, LEFT_PANEL_WIDTH, leftPanelMax, usePanelWidthStore } from "@/shared/stores/panel-width-store";

import classes from "./left-panel.module.css";

type LeftPanelProps = Omit<ComponentPropsWithoutRef<"aside">, "children"> & {
  /** このパネルを開くトップバーのボタンの種類。閉じた後にフォーカスを移す */
  opener: OpenerName;
  /** 描く要素。role="dialog" を持つパネルは section（aside は dialog の role を持てない） */
  as?: "aside" | "section";
  /** 幅の区切りの読み上げの名前。省くと区切りを描かず、幅だけを適用する */
  resizerLabel?: string | undefined;
  children: ReactNode;
};

export const LeftPanel = ({ opener, as: Element = "aside", resizerLabel, children, style, className, onPointerDownCapture, onFocusCapture, ...rest }: LeftPanelProps) => {
  const viewport = useViewportWidth();
  useFocusReturn({ opened: true, returnFocusTo: () => [openerButton(opener)] });
  const storedLeft = usePanelWidthStore((state) => state.leftWidth);
  const setLeftWidth = usePanelWidthStore((state) => state.setLeftWidth);
  const commitLeftWidth = usePanelWidthStore((state) => state.commitLeftWidth);
  const front = usePanelFrontStore((state) => state.front === "left");
  const bringToFront = usePanelFrontStore((state) => state.bringToFront);

  // パネルは URL の search で開き、開く経路が 1 つではないため、描き始めたときに前に出す
  useEffect(() => {
    bringToFront("left");
  }, [bringToFront]);

  const resizable = viewport >= LEFT_PANEL_WIDTH.resizableFrom;
  const max = leftPanelMax(viewport);
  const width = clampWidth({ width: currentLeftWidth({ leftWidth: storedLeft }), min: LEFT_PANEL_WIDTH.min, max });

  return (
    // 最後に操作したのが左のパネルなら、詳細パネル（後ろのとき z-index 30）より前に出す
    <Element
      {...rest}
      className={`${classes.panel} ${className ?? ""}`}
      // `aria-modal` を持つ場合も、Esc の処理が開いているモーダルと数えないための目印
      data-side-panel
      data-front={front || undefined}
      style={resizable ? { ...style, width } : style}
      onPointerDownCapture={(event) => {
        bringToFront("left");
        onPointerDownCapture?.(event);
      }}
      onFocusCapture={(event) => {
        bringToFront("left");
        onFocusCapture?.(event);
      }}
    >
      {children}
      {resizable && resizerLabel !== undefined ? (
        <PanelResizer
          side="right"
          width={width}
          min={LEFT_PANEL_WIDTH.min}
          max={max}
          step={LEFT_PANEL_WIDTH.step}
          label={resizerLabel}
          onChange={(next) => {
            bringToFront("left");
            setLeftWidth(next);
          }}
          onCommit={commitLeftWidth}
        />
      ) : null}
    </Element>
  );
};
