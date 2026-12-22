// モックのストーリーで、描いた画面の本文の位置に読み込み中の表示を差し込む（画面の本体へつなぐ実装までの代わり）
import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

type BodyLoadingSlotProps = {
  /** 差し込む先の要素の CSS セレクタ */
  into: string;
  /** 差し込む読み込み中の表示 */
  loading: ReactNode;
  children: ReactNode;
};

export const BodyLoadingSlot = ({ into, loading, children }: BodyLoadingSlotProps) => {
  const [slot] = useState(() => document.createElement("div"));
  useEffect(() => {
    // 画面が後から要素を追加しても、差し込んだ表示を末尾（本文を描く位置）に保つ
    const place = (): void => {
      const target = document.querySelector(into);
      if (target !== null && target.lastElementChild !== slot) target.append(slot);
    };
    const observer = new MutationObserver(place);
    observer.observe(document.body, { childList: true, subtree: true });
    place();
    return () => {
      observer.disconnect();
      slot.remove();
    };
  }, [into, slot]);
  return (
    <>
      {children}
      {createPortal(loading, slot)}
    </>
  );
};
