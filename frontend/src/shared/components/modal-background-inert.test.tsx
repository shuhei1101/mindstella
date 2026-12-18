import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";

import { ModalBackgroundInert } from "@/shared/components/modal-background-inert";

/** body の直下に、開いたモーダルを持つポータルを追加して返却する */
const openPortalModal = (): HTMLElement => {
  const portal = document.createElement("div");
  portal.setAttribute("data-portal", "true");
  const dialog = document.createElement("section");
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("aria-modal", "true");
  portal.append(dialog);
  document.body.append(portal);
  return portal;
};

afterEach(() => {
  for (const portal of document.querySelectorAll("[data-portal]")) portal.remove();
});

describe("ModalBackgroundInert", () => {
  // ポータルの中のモーダルを開いている間は背面（body の直下の描画先）に inert と aria-hidden を付け、閉じると除外する（正常系）
  test("modal_background_inert", async () => {
    // 準備
    const { container } = render(<ModalBackgroundInert />);
    expect(container.hasAttribute("inert")).toBe(false);
    // 実行（開く）
    const portal = openPortalModal();
    // 検証
    await waitFor(() => { expect(container.hasAttribute("inert")).toBe(true); });
    expect(container.getAttribute("aria-hidden")).toBe("true");
    expect(portal.hasAttribute("inert")).toBe(false);
    // 実行（閉じる）
    portal.remove();
    // 検証
    await waitFor(() => { expect(container.hasAttribute("inert")).toBe(false); });
    expect(container.hasAttribute("aria-hidden")).toBe(false);
  });

  // ポータルの外に描いたモーダル（ポータルを止めた描画）では背面に inert を付けない（正常系）
  test("modal_background_inert_when_not_in_portal", async () => {
    // 準備・実行
    const { container } = render(
      <>
        <ModalBackgroundInert />
        <section role="dialog" aria-modal="true" />
      </>,
    );
    await new Promise((resolve) => { window.setTimeout(resolve, 0); });
    // 検証
    expect(container.hasAttribute("inert")).toBe(false);
  });

  // 部品を取り除くと、付けた inert を除外する（正常系）
  test("modal_background_inert_when_unmounted", async () => {
    // 準備
    const { container, unmount } = render(<ModalBackgroundInert />);
    openPortalModal();
    await waitFor(() => { expect(container.hasAttribute("inert")).toBe(true); });
    // 実行
    unmount();
    // 検証
    expect(container.hasAttribute("inert")).toBe(false);
    expect(container.hasAttribute("aria-hidden")).toBe(false);
  });
});
