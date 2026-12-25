// mdmark の配布物の `render`・`collectMatches` を使用した差し替え。jsdom は mdmark の `mount` が要るブラウザーの API（`IntersectionObserver`・`CSS.supports` など）を持たないため、`mount` には `render` の結果を配置する
import { collectMatches, render } from "@shuhei_nishikawa/mdmark/dist/index.js";

/** `mount` に渡る指定のうち、描画に使用するもの */
type MountOptions = { el: HTMLElement; markdown: string; config?: { features?: Record<string, boolean> }; includes?: Record<string, string> };

/** 配布物の `render`・`collectMatches` と、その結果を描く要素に入れる `mount`（図と右側の目次は描かない） */
export const renderedMdmark = {
  render,
  collectMatches,
  mount: ({ el, markdown, config, includes }: MountOptions) => {
    el.innerHTML = render({ markdown, config: { features: { ...config?.features } }, ...(includes === undefined ? {} : { includes }) });
    return { destroy: () => undefined };
  },
};
