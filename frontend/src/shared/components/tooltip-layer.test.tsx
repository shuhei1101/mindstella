import { render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { ModalBackgroundInert } from "@/shared/components/modal-background-inert";
import { TooltipLayer } from "@/shared/components/tooltip-layer";

const layerOf = (): Element | null => document.querySelector("[data-tooltip-layer]");

beforeEach(() => {
  // jsdom は配置とフォーカスの表示の判定を持たない
  document.elementFromPoint = () => document.querySelector("button");
  // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
  const matches = Object.getOwnPropertyDescriptor(Element.prototype, "matches")?.value as (this: Element, selector: string) => boolean;
  vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
    return selector === ":focus-visible" ? true : matches.call(this, selector);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  Reflect.deleteProperty(document, "elementFromPoint");
  for (const portal of document.querySelectorAll("[data-portal]")) portal.remove();
});

describe("TooltipLayer", () => {
  // body の直下に、読み上げから除外した要素を描く（正常系）
  test("tooltip_layer", () => {
    // 準備
    const { container, unmount } = render(
      <>
        <button type="button" data-tooltip="列の表示" />
        <TooltipLayer />
      </>,
    );
    const layer = layerOf();
    // 実行
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true }));
    container.querySelector("button")?.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    // 検証
    expect(layer?.parentElement).toBe(document.body);
    expect(layer).toHaveAttribute("aria-hidden", "true");
    expect(layer).toHaveTextContent("列の表示");
    // 実行
    unmount();
    // 検証
    expect(layerOf()).toBeNull();
  });

  // モーダルの背面の inert の対象にしない（正常系）
  test("tooltip_layer_when_modal_open", async () => {
    // 準備
    const { container } = render(
      <>
        <ModalBackgroundInert />
        <TooltipLayer />
      </>,
    );
    // 実行
    const portal = document.createElement("div");
    portal.setAttribute("data-portal", "true");
    portal.innerHTML = '<section role="dialog" aria-modal="true"></section>';
    document.body.append(portal);
    // 検証
    await waitFor(() => { expect(container).toHaveAttribute("inert"); });
    expect(layerOf()).not.toHaveAttribute("inert");
  });
});
