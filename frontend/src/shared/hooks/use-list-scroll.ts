// 一覧（表・ボード・カード）のスクロール領域の位置を残し、画面へ戻ったときに描画の後に戻す
import { useCallback, useEffect, useRef, type RefCallback } from "react";

import type { ListPages } from "@/shared/core/paging";
import { readListScroll, writeListScroll } from "@/shared/stores/screen-state-store";

/** `key`（`{画面}:{表示形式}`）のスクロール位置を今のページと一緒に残し、行を描き終えたら 1 度だけ戻す ref を返却する。残したページと今のページが異なれば戻さない。`key` ごとに別の ref を返却し、要素に `key` の識別子を付ける */
export const useListScroll = ({ key, pages, ready }: { key: string; pages: ListPages; ready: boolean }): RefCallback<HTMLElement> => {
  const element = useRef<HTMLElement | null>(null);
  // 最新の key・ページ・ready（ref と scroll の処理から参照する）
  const latest = useRef({ key, pages, ready });
  // 位置を戻し終えた key
  const restored = useRef<string | null>(null);
  // スクロールの書き込みを待っているか
  const pending = useRef(false);

  const restore = useCallback((): void => {
    const target = element.current;
    const { key: current, ready: drawn } = latest.current;
    // 要素が無い・行を描き終えていない・戻し終えた key: 戻さない
    if (target === null || !drawn || restored.current === current) return;
    restored.current = current;
    const position = readListScroll({ key: current, pages: latest.current.pages });
    if (position === null) return;
    requestAnimationFrame(() => {
      target.scrollTop = position.top;
      target.scrollLeft = position.left;
    });
  }, []);

  const onScroll = useCallback((): void => {
    if (pending.current) return;
    pending.current = true;
    requestAnimationFrame(() => {
      pending.current = false;
      const target = element.current;
      if (target === null) return;
      writeListScroll({ key: latest.current.key, pages: latest.current.pages, position: { top: target.scrollTop, left: target.scrollLeft } });
    });
  }, []);

  // スクロール領域（ブラウザの DOM）と key・行の描画を同期する
  const pagesText = JSON.stringify(pages);
  useEffect(() => {
    latest.current = { key, pages: JSON.parse(pagesText) as ListPages, ready };
    restore();
  }, [key, pagesText, ready, restore]);

  return useCallback(
    (node: HTMLElement | null): void => {
      element.current?.removeEventListener("scroll", onScroll);
      element.current = node;
      if (node === null) return;
      // ルーターが、前の画面・表示形式の位置を引き継がないようにする
      node.dataset["scrollRestorationId"] = `list:${key}`;
      node.addEventListener("scroll", onScroll, { passive: true });
      restore();
    },
    [key, onScroll, restore],
  );
};
