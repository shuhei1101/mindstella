// React の外で組み立てた要素を配置する入れ物。`create` が変わるたびに作り直し、片付ける
import { useEffect, useRef } from "react";

/** `create` は入れ物の要素（文書に入っている）を受け取る */
export type DomHostProps = { create: (host: HTMLElement) => { node: Node | null; destroy?: () => void }; className?: string };

export const DomHost = ({ create, className }: DomHostProps) => {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const root = host.current;
    if (root === null) return undefined;
    // 前の要素を残したまま組み立て、1 回で入れ替える（先に空にすると本文のスクロール領域が縮み、位置が先頭へ詰められる）
    const { node, destroy } = create(root);
    root.replaceChildren(...(node === null ? [] : [node]));
    return () => {
      destroy?.();
    };
  }, [create]);
  return <div ref={host} className={className} />;
};
