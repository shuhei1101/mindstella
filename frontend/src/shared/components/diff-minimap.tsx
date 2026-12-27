// 差分のミニマップ（部品設計『差分のミニマップ.tsx』）。本文のスクロール領域を包み、変わった箇所のマーカーのバーを並べる
import { useEffect, useRef, type ReactNode } from "react";

import { attachMinimap } from "@/shared/core/minimap";

import classes from "./diff-minimap.module.css";

type DiffMinimapProps = {
  shown: boolean;
  /** 本文のスクロール領域を見分ける識別子。項目とタブごとに異なる値にすると、前の項目の位置を引き継がない */
  scrollId?: string | undefined;
  children: ReactNode;
  /** 開いたときに戻す本文のスクロール位置 */
  initialScrollTop?: number | undefined;
  /** 本文をスクロールした */
  onBodyScroll?: ((top: number) => void) | undefined;
};

export const DiffMinimap = ({ shown, scrollId, children, initialScrollTop, onBodyScroll }: DiffMinimapProps) => {
  const frame = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!shown || frame.current === null || body.current === null) return undefined;
    return attachMinimap({ frame: frame.current, body: body.current });
  }, [shown]);
  // 利用者が動かすまで、本文が描き直されても位置を戻し続ける（ライブラリや図の読み込みで本文は後から伸び縮みする）
  const restoring = useRef(initialScrollTop !== undefined);
  // 直前に戻した位置（代入した後に読んだ値。本文が短いときはブラウザが詰めた値）と、戻すのをやめる処理
  const restored = useRef<number | null>(null);
  const stopRestoring = useRef<() => void>(() => undefined);
  useEffect(() => {
    const element = body.current;
    const outer = frame.current;
    if (initialScrollTop === undefined || element === null || outer === null) return undefined;
    const restore = (): void => {
      // やめた後に届いた通知では戻さない
      if (!restoring.current) return;
      element.scrollTop = initialScrollTop;
      restored.current = element.scrollTop;
    };
    const resized = new ResizeObserver(restore);
    const watchChildren = (): void => {
      for (const child of element.querySelectorAll(":scope > *, :scope > * > *")) resized.observe(child);
      restore();
    };
    const mutated = new MutationObserver(watchChildren);
    const stop = (): void => {
      restoring.current = false;
      resized.disconnect();
      mutated.disconnect();
      outer.removeEventListener("wheel", stop);
      outer.removeEventListener("pointerdown", stop);
      outer.removeEventListener("keydown", stop);
    };
    stopRestoring.current = stop;
    mutated.observe(element, { childList: true, subtree: true });
    outer.addEventListener("wheel", stop, { passive: true });
    outer.addEventListener("pointerdown", stop);
    outer.addEventListener("keydown", stop);
    const handle = requestAnimationFrame(watchChildren);
    return () => {
      cancelAnimationFrame(handle);
      stop();
    };
    // 開いたときに 1 度だけ始める
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div ref={frame} className="panel-scroll">
      {/* 本文のスクロール領域。中にフォーカスできる要素が無くてもキーボードでスクロールできるようにする */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div ref={body} data-scroll-restoration-id={scrollId} tabIndex={0} role="region" aria-label="詳細の本文" data-selection-scope className={`${classes.body} panel-body`} onScroll={(event) => {
          const { scrollTop } = event.currentTarget;
          // 戻した位置と違う: wheel・pointerdown・keydown を伴わずに動かされたので、位置を戻すのをやめる（#791）
          if (restoring.current && restored.current !== null && scrollTop !== restored.current) stopRestoring.current();
          if (!restoring.current) onBodyScroll?.(scrollTop);
        }}>
        {children}
      </div>
    </div>
  );
};
