import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { describe, expect, test, vi } from "vitest";

import { useFocusReturn, type ReturnFocusTo } from "@/shared/hooks/use-focus-return";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

type PanelProps = { opened?: boolean; returnFocusTo: ReturnFocusTo };

const Panel = ({ opened = true, returnFocusTo }: PanelProps) => {
  useFocusReturn({ opened, returnFocusTo });
  return opened ? <button type="button">中</button> : null;
};

/** `main` と候補のボタンの横に、フックを使用する部品を描く */
const Screen = ({ shown, ...panel }: PanelProps & { shown: boolean }) => (
  <>
    <main />
    <button type="button">A</button>
    <button type="button">B</button>
    {shown ? <Panel {...panel} /> : null}
  </>
);

const button = (name: string): HTMLElement | null => screen.queryByRole("button", { name });

/** フォーカスを移す次のタスクが終わるまで待つ */
const settle = async (): Promise<void> => {
  await act(async () => { await new Promise((resolve) => { window.setTimeout(resolve, 50); }); });
};

describe("useFocusReturn", () => {
  // 閉じた後に、フォーカスを受けた最初の候補へ移す（正常系）
  test.each<{ name: string; candidates: () => readonly (HTMLElement | null)[]; focused: () => HTMLElement | null }>([
    { name: "first", candidates: () => [button("A"), button("B")], focused: () => button("A") },
    { name: "null_first", candidates: () => [null, button("B")], focused: () => button("B") },
    { name: "body_first", candidates: () => [document.body, button("B")], focused: () => button("B") },
    { name: "empty", candidates: () => [], focused: () => screen.getByRole("main") },
  ])("use_focus_return ($name)", async ({ candidates, focused }) => {
    // 準備
    const { rerender } = render(<Screen shown returnFocusTo={candidates} />);
    await userEvent.click(screen.getByRole("button", { name: "中" }));
    // 実行
    rerender(<Screen shown={false} returnFocusTo={candidates} />);
    // 検証
    await vi.waitFor(() => { expect(focused()).toHaveFocus(); }, WAIT_TIMEOUT_MS);
    if (focused()?.tagName === "MAIN") expect(focused()).toHaveAttribute("tabindex", "-1");
  });

  // 画面から削除した候補は受けず、次の候補へ移す（正常系）
  test("use_focus_return (removed)", async () => {
    // 準備
    const removed = document.createElement("button");
    const candidates = (): readonly (HTMLElement | null)[] => [removed, button("B")];
    const { rerender } = render(<Screen shown returnFocusTo={candidates} />);
    await userEvent.click(screen.getByRole("button", { name: "中" }));
    // 実行
    rerender(<Screen shown={false} returnFocusTo={candidates} />);
    // 検証
    await vi.waitFor(() => { expect(button("B")).toHaveFocus(); }, WAIT_TIMEOUT_MS);
  });

  // 開いている間に候補が変わった場合は、最新の候補へ移す（正常系）
  test("use_focus_return_when_candidates_changed", async () => {
    // 準備
    const latest = (): readonly (HTMLElement | null)[] => [button("B")];
    const { rerender } = render(<Screen shown returnFocusTo={() => [button("A")]} />);
    await userEvent.click(screen.getByRole("button", { name: "中" }));
    rerender(<Screen shown returnFocusTo={latest} />);
    // 実行
    rerender(<Screen shown={false} returnFocusTo={latest} />);
    // 検証
    await vi.waitFor(() => { expect(button("B")).toHaveFocus(); }, WAIT_TIMEOUT_MS);
  });

  // 閉じる処理の中で別の要素へ移したフォーカスを変えない（正常系）
  test("use_focus_return_when_not_moved (moved)", async () => {
    // 準備
    const candidates = (): readonly (HTMLElement | null)[] => [button("A")];
    const { rerender } = render(<Screen shown returnFocusTo={candidates} />);
    await userEvent.click(screen.getByRole("button", { name: "中" }));
    // 実行
    rerender(<Screen shown={false} returnFocusTo={candidates} />);
    act(() => { button("B")?.focus(); });
    await settle();
    // 検証
    expect(button("B")).toHaveFocus();
  });

  // 開発時の再実行で、開いている間にフォーカスを移さない（正常系）
  test("use_focus_return_when_not_moved (strict_mode)", async () => {
    // 実行
    render(<StrictMode><Screen shown returnFocusTo={() => [button("A")]} /></StrictMode>);
    await settle();
    // 検証
    expect(document.body).toHaveFocus();
  });

  // 閉じた直後に開き直した場合は移さない（正常系）
  test("use_focus_return_when_not_moved (reopened)", async () => {
    // 準備
    const candidates = (): readonly (HTMLElement | null)[] => [button("A")];
    const { rerender } = render(<Screen shown returnFocusTo={candidates} />);
    // 実行
    rerender(<Screen shown opened={false} returnFocusTo={candidates} />);
    rerender(<Screen shown opened returnFocusTo={candidates} />);
    await settle();
    // 検証
    expect(document.body).toHaveFocus();
  });
});
