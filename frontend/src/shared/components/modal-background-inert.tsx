// モーダルの背面を操作と読み上げの対象から除外する。ポータルの中に開いたモーダル（aria-modal の dialog）がある間、body の直下のポータルでない要素に inert と aria-hidden を付ける
import { useEffect } from "react";

/** ポータルの中に開いているモーダル */
const OPEN_MODAL_SELECTOR = "[data-portal] [role='dialog'][aria-modal='true']";

/** body の直下のうち、inert と aria-hidden を付ける要素（ポータル・スクリプト・スタイルと、もとから inert の要素を除く） */
const backgroundElements = (): Element[] =>
  [...document.body.children].filter(
    (element) => !element.hasAttribute("data-portal") && !element.hasAttribute("inert") && !element.hasAttribute("aria-hidden") && !(element instanceof HTMLScriptElement) && !(element instanceof HTMLStyleElement),
  );

/** モーダルの開閉を body の変化で追い、開いている間のみ背面に inert と aria-hidden を付ける。描く要素は持たない */
export const ModalBackgroundInert = () => {
  useEffect(() => {
    let made: Element[] = [];
    const release = (): void => {
      for (const element of made) {
        element.removeAttribute("inert");
        element.removeAttribute("aria-hidden");
      }
      made = [];
    };
    const sync = (): void => {
      const open = document.querySelector(OPEN_MODAL_SELECTOR) !== null;
      if (open && made.length === 0) {
        made = backgroundElements();
        for (const element of made) {
          element.setAttribute("inert", "");
          element.setAttribute("aria-hidden", "true");
        }
      } else if (!open) {
        release();
      }
    };
    const observer = new MutationObserver(sync);
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-modal"] });
    sync();
    return () => {
      observer.disconnect();
      release();
    };
  }, []);
  return null;
};
