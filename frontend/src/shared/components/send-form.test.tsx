import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type ComponentProps, useState } from "react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { SendForm, VoiceWave, type VoicePhase } from "@/shared/components/send-form";
import { drawWave } from "@/shared/core/voice";
import { createRecordingContext } from "@/testing/fake-canvas";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

// 「レビューに追加」の後のフォーカスの移動先（テストごとに書き換える）
const focusTarget = vi.hoisted((): { current: "input" | "submit" } => ({ current: "input" }));
vi.mock("@/shared/stores/prefs-store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/stores/prefs-store")>()),
  useFocusAfterAddTarget: () => focusTarget.current,
}));

// 波形の描画は drawWave の単体テストで確かめるため、呼ばれた引数だけを記録する
vi.mock("@/shared/core/voice", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/core/voice")>()),
  drawWave: vi.fn(),
}));

describe("SendForm", () => {
  // 溜める（正常系）
  test("send_form", async () => {
    // 準備
    const onSubmit = vi.fn();
    render(<SendForm target="D-1" loc={null} body="案 A にする" status="idle" onSubmit={onSubmit} onInput={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /レビューに追加/ }));
    // 検証
    expect(onSubmit).toHaveBeenCalledWith("D-1", null, "案 A にする");
    const submit = screen.getByRole("button", { name: "レビューに追加" });
    expect(submit).toHaveTextContent(/^$/);
    expect(submit).toHaveAttribute("data-tooltip", "レビューに追加（Ctrl+Enter）");
    expect(submit).toHaveAttribute("aria-keyshortcuts", "Control+Enter");
  });

  // 空白だけ（異常系）
  test("send_form_when_empty", async () => {
    // 準備
    const onSubmit = vi.fn();
    render(<SendForm target="D-1" loc={null} body="   " status="idle" onSubmit={onSubmit} onInput={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /レビューに追加/ }));
    // 検証
    expect(onSubmit).not.toHaveBeenCalled();
  });

  // 閉じた状態と開閉（正常系）
  test("send_form_when_closed", async () => {
    // 準備
    const onToggleOpen = vi.fn();
    render(<SendForm target="D-1" loc={null} body="案 A にする" status="idle" open={false} onSubmit={vi.fn()} onInput={vi.fn()} onToggleOpen={onToggleOpen} />);
    const toggle = screen.getByRole("button", { name: "コメントの入力を開く" });
    // 実行
    await userEvent.click(toggle);
    // 検証
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: "レビューに追加" })).toBeNull();
    expect(screen.getByText("下書き")).toBeInTheDocument();
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(onToggleOpen).toHaveBeenCalledWith(true);
  });

  // 音声入力の状態ごとのボタンと結果の行（正常系）
  test("send_form_when_voice", () => {
    // 準備と実行
    const { rerender, container } = render(<SendForm target="D-1" loc={null} body="" status="idle" voice="idle" onSubmit={vi.fn()} onInput={vi.fn()} />);
    const mic = screen.getByRole("button", { name: "音声で入力" });
    // 検証
    expect(mic.compareDocumentPosition(screen.getByRole("button", { name: "レビューに追加" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    rerender(<SendForm target="D-1" loc={null} body="" status="idle" voice="disabled" voiceReason="理由の文" onSubmit={vi.fn()} onInput={vi.fn()} />);
    const disabledMic = screen.getByRole("button", { name: "音声で入力" });
    expect(disabledMic).toHaveAttribute("aria-disabled", "true");
    expect(disabledMic).toHaveAccessibleDescription("理由の文");
    rerender(<SendForm target="D-1" loc={null} body="" status="idle" voice="recording" elapsed={72} levels={[0.2, 0.8]} onSubmit={vi.fn()} onInput={vi.fn()} />);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(container.querySelectorAll('[data-part="voice-wave"][aria-hidden="true"] canvas')).toHaveLength(1);
    expect(screen.getByRole("button", { name: "文字起こし" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "一時停止" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "文字起こし" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "レビューに追加" })).toBeNull();
    expect(screen.getByText("1:12")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByRole("status")).toHaveTextContent("録音中");
    rerender(<SendForm target="D-1" loc={null} body="確認: " status="idle" voice="transcribing" onSubmit={vi.fn()} onInput={vi.fn()} />);
    expect(screen.getByRole("button", { name: "一時停止" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "文字起こし中" })).toBeDisabled();
    expect(screen.getByRole("textbox")).toHaveAttribute("readonly");
    rerender(<SendForm target="D-1" loc={null} body="" status="idle" voice="paused" elapsed={72} levels={[0.2, 0.8]} onSubmit={vi.fn()} onInput={vi.fn()} />);
    const names = within(screen.getByRole("button", { name: "文字起こし" }).parentElement as HTMLElement).getAllByRole("button").map((button) => button.getAttribute("aria-label"));
    expect(names).toEqual(["録音を取り消す", "再開", "文字起こし"]);
    expect(screen.getByText("1:12")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByRole("status")).toHaveTextContent("一時停止中");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(container.querySelectorAll('[data-part="voice-wave"][aria-hidden="true"] canvas')).toHaveLength(1);
  });

  // 音声入力のイベント（正常系）
  test("send_form_when_voice_events", async () => {
    // 準備
    const onVoiceStart = vi.fn();
    const onVoiceCancel = vi.fn();
    const onVoicePause = vi.fn();
    const onVoiceResume = vi.fn();
    const onVoiceDone = vi.fn();
    const onVoiceBlocked = vi.fn();
    const handlers = { onVoiceStart, onVoiceCancel, onVoicePause, onVoiceResume, onVoiceDone, onVoiceBlocked, onSubmit: vi.fn(), onInput: vi.fn() };
    const { rerender } = render(<SendForm target="D-1" loc={null} body="" status="idle" voice="idle" {...handlers} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "音声で入力" }));
    rerender(<SendForm target="D-1" loc={null} body="確認: " status="idle" voice="recording" {...handlers} />);
    await userEvent.click(screen.getByRole("button", { name: "一時停止" }));
    await userEvent.click(screen.getByRole("button", { name: "文字起こし" }));
    rerender(<SendForm target="D-1" loc={null} body="確認: " status="idle" voice="paused" {...handlers} />);
    await userEvent.click(screen.getByRole("button", { name: "再開" }));
    // 実行: 確認のモーダルで「キャンセル」
    await userEvent.click(screen.getByRole("button", { name: "録音を取り消す" }));
    const dialog = await screen.findByRole("dialog", { name: "録音を取り消しますか" });
    await userEvent.click(within(dialog).getByRole("button", { name: "キャンセル" }));
    // 検証
    expect(onVoiceCancel).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "録音を取り消す" })).toHaveFocus(), WAIT_TIMEOUT_MS);
    // 実行: 確認のモーダルで「録音を取り消す」
    await userEvent.click(screen.getByRole("button", { name: "録音を取り消す" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "録音を取り消す" }));
    await userEvent.click(screen.getByRole("button", { name: "文字起こし" }));
    rerender(<SendForm target="D-1" loc={null} body="" status="idle" voice="disabled" voiceReason="理由" {...handlers} />);
    await userEvent.click(screen.getByRole("button", { name: "音声で入力" }));
    // 検証
    expect(onVoiceStart).toHaveBeenCalledTimes(1);
    expect(onVoicePause).toHaveBeenCalledTimes(1);
    expect(onVoiceResume).toHaveBeenCalledTimes(1);
    expect(onVoiceCancel).toHaveBeenCalledTimes(1);
    expect(onVoiceDone).toHaveBeenNthCalledWith(1, "D-1", null, "確認: ");
    expect(onVoiceDone).toHaveBeenNthCalledWith(2, "D-1", null, "確認: ");
    expect(onVoiceBlocked).toHaveBeenCalledTimes(1);
  });

  // 一時停止・再開を押した位置にフォーカスが残る（正常系）
  test("send_form_when_pause_resume_focus", async () => {
    // 準備: voice を使う側の状態に持つ台
    const Stage = (props: Omit<ComponentProps<typeof SendForm>, "voice">) => {
      const [voice, setVoice] = useState<VoicePhase>("recording");
      return <SendForm {...props} voice={voice} onVoicePause={() => setVoice("paused")} onVoiceResume={() => setVoice("recording")} />;
    };
    render(<Stage target="D-1" loc={null} body="" status="idle" onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "一時停止" }));
    // 検証
    expect(screen.getByRole("button", { name: "再開" })).toHaveFocus();
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "再開" }));
    // 検証
    expect(screen.getByRole("button", { name: "一時停止" })).toHaveFocus();
  });

  // 録音を終えたら入力欄へフォーカスを戻す（正常系）
  test("send_form_when_recording_ended", async () => {
    // 準備
    const props = { target: "D-1", loc: null, body: "確認: でよい", status: "idle" as const, onSubmit: vi.fn(), onInput: vi.fn() };
    const { rerender } = render(<SendForm {...props} voice="idle" />);
    const textbox = screen.getByRole<HTMLTextAreaElement>("textbox");
    await userEvent.click(textbox);
    textbox.setSelectionRange(4, 4);
    // 実行
    rerender(<SendForm {...props} voice="recording" levels={[0.5]} />);
    rerender(<SendForm {...props} voice="idle" />);
    // 検証
    const restored = screen.getByRole<HTMLTextAreaElement>("textbox");
    expect(restored).toHaveFocus();
    expect([restored.selectionStart, restored.selectionEnd]).toEqual([4, 4]);
  });

  // 既定の挙動でレビュー中に追加した結果と、ほかの入力欄で音声入力中（正常系）
  test("send_form_when_reviewed", async () => {
    // 準備と実行
    const { rerender } = render(<SendForm target="D-1" loc={null} body="" status="reviewed" onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 検証
    expect(screen.getByRole("status")).toHaveTextContent("文字起こしの結果をレビュー中に追加しました。");
    const onInput = vi.fn();
    rerender(
      <SendForm target="D-1" loc={null} body="" status="idle" voice="disabled" voiceReason="ほかの入力欄で音声入力中のため、音声で入力できません。" onSubmit={vi.fn()} onInput={onInput} />,
    );
    const mic = screen.getByRole("button", { name: "音声で入力" });
    expect(mic).toHaveAttribute("aria-disabled", "true");
    expect(mic).toHaveAccessibleDescription("ほかの入力欄で音声入力中のため、音声で入力できません。");
    await userEvent.type(screen.getByRole("textbox"), "a");
    expect(onInput).toHaveBeenCalledWith("a");
  });

  // 入力欄へ戻さない設定で、文字起こしを溜めた後は「レビューに追加」へフォーカスを移す（正常系）
  test.each([
    { status: "reviewed" as const, expected: "submit" },
    { status: "sent" as const, expected: "submit" },
    { status: "inserted" as const, expected: "input" },
  ])("send_form_when_reviewed_focus_submit ($status)", ({ status, expected }) => {
    // 準備
    focusTarget.current = "submit";
    const props = { target: "D-1", loc: null, onSubmit: vi.fn(), onInput: vi.fn() };
    const { rerender } = render(<SendForm {...props} body="確認: " status="idle" voice="transcribing" />);
    // 実行
    rerender(<SendForm {...props} body={status === "inserted" ? "確認: でよい" : ""} status={status} voice="idle" />);
    // 検証
    const focused = expected === "submit" ? screen.getByRole("button", { name: "レビューに追加" }) : screen.getByRole("textbox");
    expect(focused).toHaveFocus();
    focusTarget.current = "input";
  });
  // 残っている録音の入力欄で、破棄の確認と ✓ を出す（正常系）
  test.each([
    ["discard", "録音を破棄"],
    ["keep", "キャンセル"],
    ["done", null],
  ] as const)("send_form_when_restored (%s)", async (_case, choice) => {
    // 準備
    const onVoiceCancel = vi.fn();
    const onVoiceDone = vi.fn();
    render(<SendForm target="D-1" loc={null} body="確認: " status="idle" voice="restored" elapsed={42} onVoiceCancel={onVoiceCancel} onVoiceDone={onVoiceDone} onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 実行
    if (choice === null) {
      await userEvent.click(screen.getByRole("button", { name: "文字起こし" }));
    } else {
      await userEvent.click(screen.getByRole("button", { name: "残っている録音を破棄" }));
      const dialog = await screen.findByRole("dialog", { name: "残っている録音を破棄しますか" });
      await userEvent.click(within(dialog).getByRole("button", { name: choice }));
    }
    // 検証
    expect(screen.getByText(/残っている録音（0:42）があります。/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "一時停止" })).toBeNull();
    expect(onVoiceCancel).toHaveBeenCalledTimes(choice === "録音を破棄" ? 1 : 0);
    expect(onVoiceDone).toHaveBeenCalledTimes(choice === null ? 1 : 0);
  });

  // ローカルルールへの入力の見出しは CLAUDE.md へのコメントにする（正常系）
  test("send_form_when_local_rule", () => {
    // 準備と実行
    render(<SendForm target="local-rule" loc={null} body="" status="idle" onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 検証
    expect(document.body).toHaveTextContent("CLAUDE.md へのコメント");
    expect(document.body).not.toHaveTextContent("local-rule");
  });
});

describe("VoiceWave", () => {
  beforeEach(() => {
    vi.mocked(drawWave).mockClear();
    // jsdom のキャンバスは 2D の文脈を返さないため、呼び出しを記録する文脈を返す
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
      return createRecordingContext(this).context;
    } as never);
  });

  /** drawWave に渡した音量の並び */
  const drawnLevels = (): unknown[] => vi.mocked(drawWave).mock.calls.map((call) => call[1]);

  // 録音中は枠の中のキャンバスに波形を描く（正常系）
  test("voice_wave", () => {
    // 準備・実行
    const { container } = render(<VoiceWave voice="recording" levels={[0.2, 0.8]} />);
    // 検証
    const wave = container.querySelector('[data-part="voice-wave"]') as HTMLElement;
    expect(wave).toHaveAttribute("aria-hidden", "true");
    expect([...wave.children].map((child) => child.tagName)).toEqual(["CANVAS"]);
    expect(drawnLevels()).toContainEqual([0.2, 0.8]);
  });

  // 音量が増えても要素の追加も style の書き換えもしない（正常系）
  test("voice_wave_when_levels_change", () => {
    // 準備
    const { container, rerender } = render(<VoiceWave voice="recording" levels={[0.2]} />);
    const wave = container.querySelector('[data-part="voice-wave"]') as HTMLElement;
    const canvas = wave.firstElementChild;
    const styles = [wave.getAttribute("style"), canvas?.getAttribute("style")];
    // 実行
    rerender(<VoiceWave voice="recording" levels={[0.2, 0.8]} />);
    // 検証
    expect([...wave.children]).toEqual([canvas]);
    expect([wave.getAttribute("style"), canvas?.getAttribute("style")]).toEqual(styles);
    expect(drawnLevels().filter((levels) => JSON.stringify(levels) === "[0.2,0.8]")).toHaveLength(1);
  });

  // 一時停止中は波形を薄くする（正常系）
  test("voice_wave_when_paused", () => {
    // 準備・実行
    const { container } = render(<VoiceWave voice="paused" levels={[0.2, 0.8]} />);
    // 検証
    const wave = container.querySelector('[data-part="voice-wave"]') as HTMLElement;
    expect(wave).toHaveAttribute("data-paused");
    expect(wave).toHaveAttribute("data-paused");
    expect(drawWave).toHaveBeenCalled();
  });

  // 録音していないときは出さない（正常系）
  test.each<VoicePhase>(["idle", "transcribing"])("voice_wave_when_idle (%s)", (voice) => {
    // 準備・実行
    const { container } = render(<VoiceWave voice={voice} levels={[0.2, 0.8]} />);
    // 検証
    expect(container).toBeEmptyDOMElement();
    expect(drawWave).not.toHaveBeenCalled();
  });
});
