// 最後に描いた時の値を、再描画の条件に含めずに後から参照するフック
import { useEffect, useRef, type RefObject } from "react";

/** 描くたびに値を記録する ref を返却する。描いた本文のイベントの中で参照する（子の `useEffect` は親より先に動くため、描画の途中ではまだ前の値の場合がある） */
export const useLatest = <T>(value: T): RefObject<T> => {
  const latest = useRef(value);
  useEffect(() => {
    latest.current = value;
  });
  return latest;
};
