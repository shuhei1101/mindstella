import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { SessionInfo, SessionInfoControl, type SessionActivity, type SessionInfoData } from "@/shared/components/session-info";

const NOW = new Date("2026-12-31T06:27:00+00:00");

/** 全ての値を取得できている情報 */
const INFO: SessionInfoData = {
  context: { percent: 42, used: 424_999, limit: 1_000_000 },
  usage: { fiveHour: { percent: 24, resetsAt: "2026-12-31T20:00:00+00:00" }, weekly: { percent: 27, resetsAt: "2027-01-04T00:00:00+00:00" } },
  model: "claude-opus-5-6",
  effort: "high",
  account: "account-a",
  work: { startedAt: "2026-12-31T05:22:00+00:00" },
  tmux: { name: "ws-1", command: "tmux attach-session -t '=ws-1'" },
};

/** 項目の名前に対応する値の文字 */
const valueOf = (label: string): string => screen.getByText(label, { selector: "dt" }).nextElementSibling?.textContent ?? "";

/** navigator.clipboard を差し替える（undefined なら持たない環境にする） */
const stubClipboard = (clipboard: { writeText: (text: string) => Promise<void> } | undefined): void => {
  Object.defineProperty(navigator, "clipboard", { value: clipboard, configurable: true });
};

afterEach(() => {
  stubClipboard(undefined);
});

describe("SessionInfo", () => {
  // 7 種類の値を出す（正常系）
  test("session_info", () => {
    // 実行
    render(<SessionInfo activity="working" info={INFO} now={NOW} />);
    // 検証
    expect(valueOf("今の作業")).toBe("12/31 14:22 開始・1 時間 5 分");
    expect(valueOf("モデル")).toBe("claude-opus-5-6");
    expect(valueOf("エフォート")).toBe("high");
    expect(valueOf("アカウント")).toBe("account-a");
    expect(valueOf("tmux")).toContain("ws-1");
    expect(valueOf("コンテキスト")).toBe("上限の 42%");
    expect(screen.getByText("使用量 424,999・上限 1,000,000")).toBeInTheDocument();
    expect(valueOf("5 時間の利用枠")).toBe("24%");
    expect(screen.getByText("01/01 05:00 にリセット")).toBeInTheDocument();
    expect(valueOf("週間の利用枠")).toBe("27%");
  });

  // 値が無い理由を区別する（正常系）
  test.each<{ name: string; activity: SessionActivity; changes: Partial<SessionInfoData>; label: string; expected: string }>([
    { name: "no_work", activity: "idle", changes: { work: null }, label: "今の作業", expected: "作業していません" },
    { name: "unknown_start", activity: "working", changes: { work: { startedAt: null } }, label: "今の作業", expected: "取得できません" },
    { name: "no_model", activity: "idle", changes: { model: null }, label: "モデル", expected: "取得できません" },
    { name: "no_tmux", activity: "stopped", changes: { tmux: null }, label: "tmux", expected: "動作中のセッションはありません" },
    { name: "usage_loading", activity: "idle", changes: { usage: "loading" }, label: "週間の利用枠", expected: "取得中" },
    { name: "usage_failed", activity: "idle", changes: { usage: { fiveHour: null, weekly: null } }, label: "週間の利用枠", expected: "取得できません" },
  ])("session_info_when_absent: $name", ({ activity, changes, label, expected }) => {
    // 実行
    render(<SessionInfo activity={activity} info={{ ...INFO, ...changes }} now={NOW} />);
    // 検証
    expect(valueOf(label)).toBe(expected);
  });

  // 上限を取得できなければ、使用量のみを出す（正常系）
  test("session_info_when_no_limit", () => {
    // 実行
    render(<SessionInfo activity="idle" info={{ ...INFO, context: { percent: null, used: 424_999, limit: null } }} now={NOW} />);
    // 検証
    expect(screen.getByText("使用量 424,999")).toBeInTheDocument();
  });

  // リセットの時刻が無い利用枠は、割合のみを出す（正常系）
  test("session_info_when_no_reset", () => {
    // 実行
    render(<SessionInfo activity="idle" info={{ ...INFO, usage: { fiveHour: { percent: 0, resetsAt: null }, weekly: null } }} now={NOW} />);
    // 検証
    expect(valueOf("5 時間の利用枠")).toBe("0%");
    expect(screen.queryByText(/にリセット/)).toBeNull();
  });

  // 状態を取得できない間は、直前の値を出さない（異常系）
  test("session_info_when_unknown", () => {
    // 実行
    render(<SessionInfo activity="unknown" info={INFO} now={NOW} />);
    // 検証
    expect(screen.getAllByText("取得できません")).toHaveLength(8);
    expect(screen.queryByText("claude-opus-5-6")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  // 取得中から値に替わったことを、読み上げる範囲の中で伝える（正常系）
  test("session_info_when_usage_loaded", () => {
    // 準備
    const { rerender } = render(<SessionInfo activity="idle" info={{ ...INFO, usage: "loading" }} now={NOW} />);
    const live = within(screen.getByText("5 時間の利用枠").nextElementSibling as HTMLElement).getByRole("status");
    // 実行
    rerender(<SessionInfo activity="idle" info={INFO} now={NOW} />);
    // 検証
    expect(live).toBeInTheDocument();
    expect(live).toHaveTextContent("24%");
  });
});

/** 閉じているアイコンを描き、開いて、中へフォーカスが移った状態にする */
const openInfo = () => {
  const onOpenChange = vi.fn<(open: boolean) => void>();
  render(
    <>
      <SessionInfoControl activity="idle" info={INFO} now={NOW} onOpenChange={onOpenChange} />
      <p>外側</p>
    </>,
  );
  const button = screen.getByRole("button", { name: "セッションの状態: 待機" });
  fireEvent.click(button);
  return { button, dialog: screen.getByRole("dialog", { name: "セッションの情報" }), onOpenChange };
};

describe("SessionInfoControl", () => {
  // 押すと情報を開き、中へフォーカスを移す（正常系）
  test("session_info_control", () => {
    // 実行
    const { button, dialog, onOpenChange } = openInfo();
    // 検証
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(dialog).toHaveFocus();
    expect(onOpenChange.mock.calls).toEqual([[true]]);
  });

  // どの方法で閉じても、1 回のみ伝える（正常系）
  test.each([
    { name: "icon", close: ({ button }: { button: HTMLElement; dialog: HTMLElement }) => { fireEvent.click(button); } },
    { name: "outside", close: () => { fireEvent.mouseDown(screen.getByText("外側")); } },
    { name: "escape", close: ({ dialog }: { button: HTMLElement; dialog: HTMLElement }) => { fireEvent.keyDown(dialog, { key: "Escape" }); } },
  ])("session_info_control_when_closed: $name", ({ close }) => {
    // 準備
    const { button, dialog, onOpenChange } = openInfo();
    // 実行
    act(() => { close({ button, dialog }); });
    // 検証
    expect(onOpenChange.mock.calls).toEqual([[true], [false]]);
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  // Esc で閉じると、アイコンへフォーカスを戻す（正常系）
  test("session_info_control_when_escape", () => {
    // 準備
    const { button, dialog } = openInfo();
    // 実行
    fireEvent.keyDown(dialog, { key: "Escape" });
    // 検証
    expect(button).toHaveFocus();
  });

  // tmux のコマンドをコピーしても、情報を開いたままにする（正常系）
  test("session_info_control_when_copied", async () => {
    // 準備
    const writeText = vi.fn<(text: string) => Promise<void>>(() => Promise.resolve());
    stubClipboard({ writeText });
    const { dialog, onOpenChange } = openInfo();
    // 実行
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "tmux のコマンドをコピー" }));
      await Promise.resolve();
    });
    // 検証
    expect(writeText).toHaveBeenCalledExactlyOnceWith("tmux attach-session -t '=ws-1'");
    expect(onOpenChange.mock.calls).toEqual([[true]]);
  });
});
