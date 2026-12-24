import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { LeftPanel } from "@/shared/components/left-panel";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { usePanelWidthStore } from "@/shared/stores/panel-width-store";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

/** 表示の幅を差し替え、901px 以上かの matchMedia もその幅で返却する */
const stubViewport = (width: number): void => {
  window.innerWidth = width;
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("min-width: 901px") ? width >= 901 : false,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
};

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  usePanelWidthStore.setState({ leftWidth: null, detailWidth: null });
  usePanelFrontStore.setState({ front: "left" });
});

const renderPanel = (resizerLabel?: string) =>
  render(
    <LeftPanel opener="comments" aria-label="コメント" resizerLabel={resizerLabel}>
      <p>中身</p>
    </LeftPanel>,
  );

describe("LeftPanel", () => {
  // 右端の区切りで幅を変えて残す（正常系）
  test("left_panel_when_resized", () => {
    // 準備
    stubViewport(1440);
    renderPanel("コメントの一覧の幅");
    const separator = screen.getByRole("separator", { name: "コメントの一覧の幅" });
    // 実行
    fireEvent.keyDown(separator, { key: "ArrowRight" });
    fireEvent.keyDown(separator, { key: "ArrowRight" });
    // 検証
    expect(screen.getByRole("complementary", { name: "コメント" }).style.width).toBe("416px");
    expect(localStorage.getItem("mindmap-left-panel-width")).toBe("416");
  });

  // 残した幅で開く（正常系）
  test("left_panel_when_width_saved", () => {
    // 準備
    stubViewport(1440);
    localStorage.setItem("mindmap-left-panel-width", "520");
    // 実行
    renderPanel("コメントの一覧の幅");
    // 検証
    expect(screen.getByRole("complementary", { name: "コメント" }).style.width).toBe("520px");
    expect(screen.getByRole("separator", { name: "コメントの一覧の幅" })).toHaveAttribute("aria-valuenow", "520");
  });

  // 上限は表示の幅から余白を引いた幅で、詳細パネルの幅によらない（正常系）
  test("left_panel_when_over_max", () => {
    // 準備
    stubViewport(1440);
    localStorage.setItem("mindmap-left-panel-width", "1500");
    usePanelWidthStore.setState({ leftWidth: 1500, detailWidth: 960 });
    // 実行
    renderPanel("コメントの一覧の幅");
    // 検証
    expect(screen.getByRole("complementary", { name: "コメント" }).style.width).toBe("1396px");
    expect(screen.getByRole("separator", { name: "コメントの一覧の幅" })).toHaveAttribute("aria-valuemax", "1396");
    expect(localStorage.getItem("mindmap-left-panel-width")).toBe("1500");
  });

  // 900px 以下は区切りを描かない（正常系）
  test("left_panel_when_narrow", () => {
    // 準備
    stubViewport(900);
    // 実行
    renderPanel("コメントの一覧の幅");
    // 検証
    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: "コメント" }).style.width).toBe("");
  });

  // resizerLabel を省くと区切りを描かず、共有した幅で開く（正常系）
  test("left_panel_without_resizer", () => {
    // 準備
    stubViewport(1440);
    usePanelWidthStore.setState({ leftWidth: 520 });
    // 実行
    renderPanel();
    // 検証
    expect(screen.getByRole("complementary", { name: "コメント" }).style.width).toBe("520px");
    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
  });

  // 開いたとき・中を押したとき・中へフォーカスが移ったときに前に出る（正常系）
  test.each([
    { name: "描いた直後", operate: (): void => undefined, front: true, side: "left" },
    {
      name: "詳細パネルを前に出した",
      operate: (): void => {
        act(() => { usePanelFrontStore.getState().bringToFront("detail"); });
      },
      front: false,
      side: "detail",
    },
    {
      name: "中のボタンを押した",
      operate: (): void => {
        act(() => { usePanelFrontStore.getState().bringToFront("detail"); });
        fireEvent.pointerDown(screen.getByRole("button", { name: "中のボタン" }));
      },
      front: true,
      side: "left",
    },
    {
      name: "中のボタンにフォーカスした",
      operate: (): void => {
        act(() => { usePanelFrontStore.getState().bringToFront("detail"); });
        fireEvent.focus(screen.getByRole("button", { name: "中のボタン" }));
      },
      front: true,
      side: "left",
    },
  ])("left_panel_front_when_operated: $name", ({ operate, front, side }) => {
    // 準備
    stubViewport(1440);
    render(
      <LeftPanel opener="comments" aria-label="コメント" resizerLabel="コメントの一覧の幅">
        <button type="button">中のボタン</button>
      </LeftPanel>,
    );
    // 実行
    operate();
    // 検証
    const panel = screen.getByRole("complementary", { name: "コメント" });
    if (front) expect(panel).toHaveAttribute("data-front");
    else expect(panel).not.toHaveAttribute("data-front");
    expect(usePanelFrontStore.getState().front).toBe(side);
  });

  // section のダイアログとして描き、共有した幅で開く（正常系）
  test("left_panel_as_section", () => {
    // 準備
    stubViewport(1440);
    usePanelWidthStore.setState({ leftWidth: 520 });
    // 実行
    render(
      <LeftPanel opener="display" as="section" role="dialog" aria-label="表示の設定">
        <p>中身</p>
      </LeftPanel>,
    );
    // 検証
    const panel = screen.getByRole("dialog", { name: "表示の設定" });
    expect(panel.tagName).toBe("SECTION");
    expect(panel.style.width).toBe("520px");
  });
});

describe("LeftPanel mark", () => {
  // モーダルと区別する属性を持つ（正常系）
  test("left_panel_side_mark", () => {
    // 実行
    render(<LeftPanel opener="display" as="section" role="dialog" aria-modal="true" aria-label="表示の設定"><p>中身</p></LeftPanel>);
    // 検証
    expect(screen.getByRole("dialog", { name: "表示の設定" })).toHaveAttribute("data-side-panel");
  });
});

describe("LeftPanel focus", () => {
  // 閉じた後に、パネルを開くトップバーのボタンへフォーカスを移す（正常系）
  test.each([
    { name: "opener", opener: true },
    { name: "none", opener: false },
  ])("left_panel_when_closed ($name)", async ({ opener }) => {
    // 準備
    const Host = ({ open }: { open: boolean }) => (
      <>
        {opener ? <button type="button" data-focus="open:pending">保存待ち</button> : null}
        <main />
        {open ? <LeftPanel opener="pending" aria-label="保存待ちの編集"><button type="button">中</button></LeftPanel> : null}
      </>
    );
    const { rerender } = render(<Host open />);
    await userEvent.click(screen.getByRole("button", { name: "中" }));
    // 実行
    rerender(<Host open={false} />);
    // 検証
    await vi.waitFor(() => { expect(opener ? screen.getByRole("button", { name: "保存待ち" }) : screen.getByRole("main")).toHaveFocus(); }, WAIT_TIMEOUT_MS);
  });
});
