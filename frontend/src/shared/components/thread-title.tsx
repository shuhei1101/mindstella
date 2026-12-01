// スレッドの見出しのタイトル。書き込みの並びの位置によらず 1 行にして末尾を「…」にし、収まらないときだけタイトルの下の行の開閉のボタンで全文を開く
import { useId, useLayoutEffect, useRef, useState, type RefObject } from "react";

import { Icon } from "@/shared/components/icon";
import { RecordText } from "@/shared/components/record-text";
import { Button } from "@/shared/components/ui/button";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { cn } from "@/shared/lib/cn";

/** 全文の幅が、見えている幅を超えたとみなす余裕（小数の丸め） */
const TRUNCATE_TOLERANCE_PX = 1;

export type ThreadTitleProps = {
  title: string;
  /** タイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  /** タイトルの中の ID のリンクを押したとき */
  onOpen?: (id: string) => void;
};

/** 1 行に収まらないかを、描いた直後は画面に出す前に、その後はタイトルの幅が変わるたびに測る（ブラウザの ResizeObserver と同期する）。全文を開いている間は測らずに前の値を保つ */
const useExceedsLine = (box: RefObject<HTMLSpanElement | null>, title: string, open: boolean): boolean => {
  const [exceeds, setExceeds] = useState(false);
  // 開閉のボタンの行の有無で見出しの高さが決まるため、スレッドが最新の書き込みへスクロールする前に測り終える
  useLayoutEffect(() => {
    const element = box.current;
    if (element === null || open) return undefined;
    const measure = (): void => {
      setExceeds(element.scrollWidth > element.clientWidth + TRUNCATE_TOLERANCE_PX);
    };
    measure();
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
  }, [box, title, open]);
  return exceeds;
};

type TitleToggleProps = { open: boolean; controls: string; onToggle: () => void };

/** 1 行に省略したタイトルの全文を開く・閉じるボタン。タイトルの下の行に配置する */
const TitleToggle = ({ open, controls, onToggle }: TitleToggleProps) => (
  <Button variant="ghost" aria-expanded={open} aria-controls={controls} data-part="more" aria-label={open ? "タイトルを折りたたむ" : "タイトルの続きを表示"} className="relative -ml-2 h-7 font-normal pointer-coarse:after:absolute pointer-coarse:after:inset-x-0 pointer-coarse:after:-inset-y-2" onClick={onToggle}>
    <Icon name="chev" className={open ? "-rotate-90" : "rotate-90"} />
    <span>{open ? "折りたたむ" : "続きを表示"}</span>
  </Button>
);

export const ThreadTitle = ({ title, lookup, onOpen }: ThreadTitleProps) => {
  const textId = useId();
  const box = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const exceeds = useExceedsLine(box, title, open);
  const clamped = exceeds && !open;
  return (
    <span data-part="thread-title" data-clamped={clamped ? "" : undefined} className="flex min-w-0 flex-1 flex-col items-start">
      <span
        ref={box}
        id={textId}
        title={open ? undefined : title}
        // 全文を開いた間は見出しの中でスクロールするため、キーボードでもスクロールの領域へ移れるようにする
        {...(open ? { tabIndex: 0, role: "region", "aria-label": "スレッドのタイトルの全文" } : {})}
        className={cn("w-full min-w-0", open ? "max-h-72 overflow-y-auto wrap-anywhere focus-visible:outline-2 focus-visible:outline-ring" : "truncate")}
      >
        <RecordText text={title} mode="link" lookup={lookup} {...(onOpen === undefined ? {} : { onOpen })} />
      </span>
      {exceeds || open ? <TitleToggle open={open} controls={textId} onToggle={() => { setOpen((value) => !value); }} /> : null}
    </span>
  );
};
