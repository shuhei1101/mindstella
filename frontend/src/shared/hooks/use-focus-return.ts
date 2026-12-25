// 閉じた後のフォーカスの移動。モーダル・パネル・ドロワーが、閉じた後にフォーカスを決めた要素へ移す
import { useEffect, useRef, useState, type RefObject } from "react";

import { focusReturned } from "@/shared/core/focus-targets";
import { useLatest } from "@/shared/hooks/use-latest";

/** 閉じた後にフォーカスを移す候補を、優先する順に返却する関数。閉じた後の画面を描き終えてから呼ぶ */
export type ReturnFocusTo = () => readonly (HTMLElement | null)[];

/** 候補を先頭から順に試し、フォーカスを受けた要素で終える。どれも受けなければ画面の `main` へ移す */
const focusFirst = (candidates: readonly (Element | null)[]): void => {
  for (const candidate of candidates) {
    // body は、押した要素へフォーカスを移さないブラウザで、押した要素の代わりに記録される
    if (!(candidate instanceof HTMLElement) || candidate === document.body) continue;
    if (focusReturned(candidate)) return;
  }
  const main = document.querySelector("main");
  if (main === null) return;
  if (!main.hasAttribute("tabindex")) main.tabIndex = -1;
  main.focus({ preventScroll: true });
};

/** 最新の候補を取得してフォーカスを移す。`returnFocusTo` が無ければ、開く前にフォーカスがあった要素 `element` へ移す */
const returnFocus = ({ returnFocusTo, element }: { returnFocusTo: RefObject<ReturnFocusTo | undefined>; element: Element | null }): void => {
  const candidates = returnFocusTo.current?.();
  if (candidates !== undefined) focusFirst(candidates);
  else if (element !== document.body) focusFirst([element]);
};

/** `opened` が偽になったか、使用する部品が画面から削除された後に、フォーカスがどの要素にも無ければ候補へ移す。`returnFocusTo` が無ければ、開く前にフォーカスがあった要素へ移す。Mantine の `returnFocus` は、開いた状態で描き始める部品と、元のボタンを描き直す画面では元へ戻せない */
export const useFocusReturn = ({ opened, returnFocusTo }: { opened: boolean; returnFocusTo: ReturnFocusTo | undefined }): void => {
  const [recorded, setRecorded] = useState(() => ({ opened, element: opened ? document.activeElement : null }));
  // 中身がフォーカスを移す前に、開いた描画の間に記録する
  if (recorded.opened !== opened) setRecorded({ opened, element: opened ? document.activeElement : recorded.element });
  const latest = useLatest(returnFocusTo);
  const active = useRef(false);
  const { element } = recorded;
  useEffect(() => {
    if (!opened) return undefined;
    active.current = true;
    return () => {
      active.current = false;
      // 背面の inert は閉じた後の DOM の変化で解除されるため、次のタスクで移す
      window.setTimeout(() => {
        // 再び開いたか、使用する側が別の要素へ移した
        if (active.current || document.activeElement !== document.body) return;
        returnFocus({ returnFocusTo: latest, element });
      });
    };
  }, [latest, opened, element]);
};
