import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { COPIED_RESET_MS, CopyPathButton } from "@/shared/components/copy-path-button";
import { ModalFrame } from "@/shared/components/modal-frame";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

const PATH = "/home/u/ws/docs/A-1.mark.md";

/** navigator.clipboard を差し替える（undefined なら持たない環境にする） */
const stubClipboard = (clipboard: { writeText: (text: string) => Promise<void> } | undefined) => {
  Object.defineProperty(navigator, "clipboard", { value: clipboard, configurable: true });
};

afterEach(() => {
  vi.useRealTimers();
  stubClipboard(undefined);
});

describe("CopyPathButton", () => {
  // 書き込めたらチェックに替えて読み上げる（正常系）
  test("copy_path_button", async () => {
    // 準備
    const writeText = vi.fn<(text: string) => Promise<void>>(() => Promise.resolve());
    stubClipboard({ writeText });
    render(<CopyPathButton path={PATH} label="パスをコピー" />);
    // 実行
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "パスをコピー" }));
      await Promise.resolve();
    });
    // 検証
    expect(writeText).toHaveBeenCalledExactlyOnceWith(PATH);
    expect(screen.getByRole("button", { name: "パスをコピー" })).toHaveAttribute("data-tooltip", "コピーしました");
    expect(screen.getByRole("status")).toHaveTextContent("コピーしました");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  // 2 秒後に待機へ戻る（正常系）
  test("copy_path_button_when_reset", async () => {
    // 準備
    vi.useFakeTimers();
    stubClipboard({ writeText: () => Promise.resolve() });
    render(<CopyPathButton path={PATH} label="パスをコピー" />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "パスをコピー" }));
      await Promise.resolve();
    });
    // 実行
    act(() => {
      vi.advanceTimersByTime(COPIED_RESET_MS);
    });
    // 検証
    expect(screen.getByRole("button", { name: "パスをコピー" })).toHaveAttribute("data-tooltip", "パスをコピー");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  // 書き込めないときは選んだ状態のパスを出す（異常系）
  test.each([
    { name: "rejected", clipboard: { writeText: () => Promise.reject(new DOMException("denied", "NotAllowedError")) } },
    { name: "missing", clipboard: undefined },
  ])("copy_path_button_when_failed ($name)", async ({ clipboard }) => {
    // 準備
    stubClipboard(clipboard);
    render(<CopyPathButton path={PATH} label="パスをコピー" />);
    // 実行
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "パスをコピー" }));
      await Promise.resolve();
    });
    // 検証
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("パスをコピーできませんでした。下のパスを選んでコピーしてください。");
    const input = screen.getByDisplayValue(PATH);
    expect(input).toHaveAttribute("readonly");
    expect((input as HTMLInputElement).selectionStart).toBe(0);
    expect((input as HTMLInputElement).selectionEnd).toBe(PATH.length);
  });

  // Esc でポップオーバーを閉じてボタンへ戻る（正常系）
  test("copy_path_button_when_escape", async () => {
    // 準備
    stubClipboard({ writeText: () => Promise.reject(new DOMException("denied", "NotAllowedError")) });
    render(<CopyPathButton path={PATH} label="パスをコピー" />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "パスをコピー" }));
      await Promise.resolve();
    });
    await screen.findByRole("alert");
    // 実行
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    // 検証
    await vi.waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    }, WAIT_TIMEOUT_MS);
    expect(screen.getByRole("button", { name: "パスをコピー" })).toHaveFocus();
  });
});

describe("CopyPathButton in a modal", () => {
  // モーダルの中の Esc はポップオーバーのみを閉じる（正常系）
  test("copy_path_button_when_escape_in_modal", async () => {
    // 準備
    stubClipboard({ writeText: () => Promise.reject(new DOMException("denied", "NotAllowedError")) });
    const onClose = vi.fn();
    render(<ModalFrame title="詳細" onClose={onClose}><CopyPathButton path={PATH} label="パスをコピー" /></ModalFrame>);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "パスをコピー" }));
      await Promise.resolve();
    });
    await screen.findByRole("alert");
    // 実行
    fireEvent.keyDown(screen.getByRole("textbox", { name: "パスをコピー" }), { key: "Escape" });
    // 検証
    await vi.waitFor(() => { expect(screen.queryByRole("alert")).not.toBeInTheDocument(); }, WAIT_TIMEOUT_MS);
    expect(onClose).not.toHaveBeenCalled();
  });
});
