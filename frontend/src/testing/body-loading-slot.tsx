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
  const [slot, setSlot] = useState<Element | null>(null);
  useEffect(() => {
    const find = (): void => {
      setSlot(document.querySelector(into));
    };
    const observer = new MutationObserver(find);
    observer.observe(document.body, { childList: true, subtree: true });
    find();
    return () => {
      observer.disconnect();
    };
  }, [into]);
  return (
    <>
      {children}
      {slot === null ? null : createPortal(loading, slot)}
    </>
  );
};
