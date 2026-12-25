// 最後に描いた時の値を、再描画の条件に含めずに後から参照するフック
import { useEffect, useRef, type RefObject } from "react";

/** 描くたびに値を記録する ref を返却する。イベントか購読の通知を受けた時、同じ部品でこの呼び出しより後に記載した `useEffect` の本体、`useEffect` の片付けから遅らせた次のタスクの中で参照する（描画の途中・子の `useEffect`・片付けの中では、まだ前の値の場合がある） */
export const useLatest = <T>(value: T): RefObject<T> => {
  const latest = useRef(value);
  useEffect(() => {
    latest.current = value;
  });
  return latest;
};
