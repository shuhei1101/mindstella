// 要素の中身が見えている大きさを超えたか（1 行に省略・折りたたみした文が収まらないか）を測る
import { useLayoutEffect, useState, type RefObject } from "react";

import { watchFonts } from "@/shared/core/font-load";

/** 全文の大きさが、見えている大きさを超えたとみなす余裕（小数の丸め） */
const OVERFLOW_TOLERANCE_PX = 1;

/** 測る向き。`inline` は横（1 行の省略）、`block` は縦（行数の折りたたみ） */
export type OverflowAxis = "inline" | "block";

type UseOverflowsArgs = {
  box: RefObject<HTMLElement | null>;
  axis: OverflowAxis;
  /** 全文を開いている間は測らずに前の値を保つ */
  open: boolean;
};

const exceeds = ({ element, axis }: { element: HTMLElement; axis: OverflowAxis }): boolean =>
  axis === "inline" ? element.scrollWidth > element.clientWidth + OVERFLOW_TOLERANCE_PX : element.scrollHeight > element.clientHeight + OVERFLOW_TOLERANCE_PX;

/** 描くたびに画面に出す前に測り（中身だけが変わり要素の大きさが変わらない場合も拾う）、要素の大きさが変わったときは ResizeObserver を、書体が適用されたときは通知を受けて次の描画の前に測る。監視は向きと開閉が変わったときだけ張り直す */
export const useOverflows = ({ box, axis, open }: UseOverflowsArgs): boolean => {
  const [overflows, setOverflows] = useState(false);
  useLayoutEffect(() => {
    const element = box.current;
    if (element === null || open) return;
    const measure = (): void => {
      setOverflows(exceeds({ element, axis }));
    };
    measure();
  });
  useLayoutEffect(() => {
    const element = box.current;
    if (element === null || open || typeof ResizeObserver !== "function") return undefined;
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        setOverflows(exceeds({ element, axis }));
      });
    });
    observer.observe(element);
    // 書体が適用されると、要素の大きさが変わらずに文字の幅だけが変わることがある
    const stopWatchingFonts = watchFonts(() => { setOverflows(exceeds({ element, axis })); });
    return () => {
      stopWatchingFonts();
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [box, axis, open]);
  return overflows;
};
