// トップバーの下の通知・警告のバーの本文。狭い幅では 1 行に折りたたんで末尾を「…」にし、収まらないときだけ本文の横の開閉のボタンで全文を開く
import { useId, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";

import { Icon } from "@/shared/components/icon";
import { Button } from "@/shared/components/ui/button";
import { cn } from "@/shared/lib/cn";

/** 全文の高さが、見えている高さを超えたとみなす余裕（小数の丸め） */
const CLAMP_TOLERANCE_PX = 1;

export type BandFoldProps = {
  children: ReactNode;
  /** 本文を読み上げる役割。バーの外側が役割を持つときは省く */
  role?: "status";
};

/** 1 行に収まらないかを、描いた直後は画面に出す前に、その後は本文の大きさが変わるたびに測る（ブラウザの ResizeObserver と同期する）。全文を開いている間は測らずに前の値を保つ */
const useExceedsLine = (box: RefObject<HTMLDivElement | null>, content: ReactNode, open: boolean): boolean => {
  const [exceeds, setExceeds] = useState(false);
  useLayoutEffect(() => {
    const element = box.current;
    if (element === null || open) return undefined;
    const measure = (): void => {
      setExceeds(element.scrollHeight > element.clientHeight + CLAMP_TOLERANCE_PX);
    };
    measure();
    if (typeof ResizeObserver !== "function") return undefined;
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    });
    observer.observe(element);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [box, content, open]);
  return exceeds;
};

export const BandFold = ({ children, role }: BandFoldProps) => {
  const textId = useId();
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const exceeds = useExceedsLine(box, children, open);
  return (
    <>
      <div ref={box} id={textId} role={role} data-part="band-text" className={cn("min-w-0 flex-1 wrap-anywhere", open ? undefined : "max-sm:line-clamp-1")}>
        {children}
      </div>
      {exceeds || open ? (
        <Button variant="ghost" size="icon" className="flex-none" aria-expanded={open} aria-controls={textId} aria-label={open ? "通知を折りたたむ" : "通知の全文を表示"} title={open ? "通知を折りたたむ" : "通知の全文を表示"} onClick={() => { setOpen((value) => !value); }}>
          <Icon name="chev" className={open ? "-rotate-90" : "rotate-90"} />
        </Button>
      ) : null}
    </>
  );
};
