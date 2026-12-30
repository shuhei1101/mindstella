// React の外で組み立てた要素を入れ物に配置し、入れ替えた後と画面から削除する時に片付けるフック
// mdmark は状態の変更を同じタスクの終わりに保存し、`useEffect` は後のタスクで動くため、新規の本文が復元する前に保存が終わる
import { useEffect, useRef, type RefObject } from "react";

/** 入れ物の要素（文書に入っている）を受け取り、配置する要素と片付ける関数を返却する */
export type CreateNode = (host: HTMLElement) => { node: Node | null; destroy?: () => void };

/** `create` が変わるたびに要素を組み立てて入れ替え、入れ替えた後に前の要素を片付ける。`create` が null の間は入れ物を空にする。入れ物に指定する ref を返却する */
export const useDrawnNode = (create: CreateNode | null): RefObject<HTMLDivElement | null> => {
  const host = useRef<HTMLDivElement>(null);
  /** 今の要素を片付ける関数 */
  const destroy = useRef<(() => void) | null>(null);
  useEffect(() => {
    const root = host.current;
    const destroyBefore = destroy.current;
    // 前の要素を残したまま組み立て、1 回で入れ替えてから前の要素を片付ける（先に空にすると本文のスクロール領域が縮み、位置が先頭へ詰められる）
    const drawn = root === null || create === null ? { node: null } : create(root);
    root?.replaceChildren(...(drawn.node === null ? [] : [drawn.node]));
    destroy.current = drawn.destroy ?? null;
    destroyBefore?.();
  }, [create]);
  useEffect(
    () => () => {
      destroy.current?.();
      destroy.current = null;
    },
    [],
  );
  return host;
};
