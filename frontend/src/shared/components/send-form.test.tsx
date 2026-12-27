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

/** 「挿入」と同じ並びのボタンの読み上げの名前（左から） */
const voiceButtonNames = (): (string | null)[] => within(screen.getByRole("button", { name: "挿入" }).parentElement as HTMLElement).getAllByRole("button").map((button) => button.getAttribute("aria-label"));

describe("SendForm", () => {
  // 溜める（正常系）
  test("send_form", async () => {
    // 準備
    const onSubmit = vi.fn();
    render(<SendForm target="D-1" loc={null} body="案 A にする" status="idle" onSubmit={onSubmit} onInput={vi.fn()} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /レビューに追加/ }));
    // 検証
    expect(onSubmit).toHaveBeenCalledWith({ target: "D-1", loc: null, body: "案 A にする" });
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
    expect(screen.getByRole("button", { name: "挿入" })).toHaveFocus();
    expect(voiceButtonNames()).toEqual(["一時停止", "挿入", "レビューに追加"]);
    for (const name of ["一時停止", "挿入", "レビューに追加"]) expect(screen.getByRole("button", { name })).toBeEnabled();
    expect(screen.getByText("1:12")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByRole("status")).toHaveTextContent("録音中");
    rerender(<SendForm target="D-1" loc={null} body="確認: " status="idle" voice="transcribing" finishing="insert" onSubmit={vi.fn()} onInput={vi.fn()} />);
    for (const name of ["一時停止", "文字起こし中", "レビューに追加"]) expect(screen.getByRole("button", { name })).toBeDisabled();
    expect(screen.getByRole("textbox")).toHaveAttribute("readonly");
    rerender(<SendForm target="D-1" loc={null} body="" status="idle" voice="paused" elapsed={72} levels={[0.2, 0.8]} onSubmit={vi.fn()} onInput={vi.fn()} />);
    expect(voiceButtonNames()).toEqual(["録音を取り消す", "再開", "挿入", "レビューに追加"]);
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
    await userEvent.click(screen.getByRole("button", { name: "挿入" }));
    await userEvent.click(screen.getByRole("button", { name: "レビューに追加" }));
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
    await userEvent.click(screen.getByRole("button", { name: "挿入" }));
    await userEvent.click(screen.getByRole("button", { name: "レビューに追加" }));
    rerender(<SendForm target="D-1" loc={null} body="" status="idle" voice="disabled" voiceReason="理由" {...handlers} />);
    await userEvent.click(screen.getByRole("button", { name: "音声で入力" }));
    // 検証
    expect(onVoiceStart).toHaveBeenCalledTimes(1);
    expect(onVoicePause).toHaveBeenCalledTimes(1);
    expect(onVoiceResume).toHaveBeenCalledTimes(1);
    expect(onVoiceCancel).toHaveBeenCalledTimes(1);
    expect(onVoiceDone.mock.calls).toEqual([["insert"], ["submit"], ["insert"], ["submit"]]);
    expect(onVoiceBlocked).toHaveBeenCalledTimes(1);
  });

  // 一時停止・再開を押した位置にフォーカスが残る（正常系）
  test("send_form_when_pause_resume_focus", async () => {
    // 準備: voice を使う側の状態に持つ台
    const Stage = (props: Omit<ComponentProps<typeof SendForm>, "voice">) => {
      const [voice, setVoice] = useState<VoicePhase>("recording");
      return <SendForm {...props} voice={voice} onVoicePause={() => { setVoice("paused"); }} onVoiceResume={() => { setVoice("recording"); }} />;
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

  // ほかの入力欄で音声入力中（正常系）
  test("send_form_when_voice_busy", async () => {
    // 準備
    const onInput = vi.fn();
    render(<SendForm target="D-1" loc={null} body="" status="idle" voice="disabled" voiceReason="ほかの入力欄で音声入力中のため、音声で入力できません。" onSubmit={vi.fn()} onInput={onInput} />);
    // 実行
    await userEvent.type(screen.getByRole("textbox"), "a");
    // 検証
    const mic = screen.getByRole("button", { name: "音声で入力" });
    expect(mic).toHaveAttribute("aria-disabled", "true");
    expect(mic).toHaveAccessibleDescription("ほかの入力欄で音声入力中のため、音声で入力できません。");
    expect(onInput).toHaveBeenCalledWith("a");
  });

  // 文字起こし中は押したボタンの位置に回るマーカーを出す（正常系）
  test.each([
    { finishing: "insert" as const, names: ["一時停止", "文字起こし中", "レビューに追加"] },
    { finishing: "submit" as const, names: ["一時停止", "挿入", "文字起こし中"] },
  ])("send_form_when_transcribing ($finishing)", ({ finishing, names }) => {
    // 準備と実行
    const { container } = render(<SendForm target="D-1" loc={null} body="確認: " status="idle" voice="transcribing" finishing={finishing} onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 検証
    const busy = screen.getByRole("button", { name: "文字起こし中" });
    expect(within(busy.parentElement as HTMLElement).getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual(names);
    expect(busy).toHaveAttribute("aria-busy", "true");
    expect(busy).toHaveAttribute("data-focus", "voice-busy");
    expect(container.querySelector('[data-focus="voice-insert"]')).toBeNull();
  });

  // 右端のボタンで終えた後は、失敗した場合のみ入力欄へフォーカスを移す（正常系）
  test.each([
    { name: "insert", finishing: "insert" as const, steps: [{ voice: "idle", status: "inserted" }] as const, focuses: 1 },
    { name: "saved", finishing: "submit" as const, steps: [{ voice: "idle", status: "idle" }, { voice: "idle", status: "saved" }] as const, focuses: 0 },
    { name: "failed_later", finishing: "submit" as const, steps: [{ voice: "idle", status: "idle" }, { voice: "idle", status: "voice-failed" }] as const, focuses: 1 },
    { name: "failed_at_once", finishing: "submit" as const, steps: [{ voice: "idle", status: "voice-failed" }] as const, focuses: 1 },
    { name: "stopped_later", finishing: "submit" as const, steps: [{ voice: "idle", status: "idle" }, { voice: "disabled", status: "voice-failed" }] as const, focuses: 1 },
    { name: "stopped_at_once", finishing: "submit" as const, steps: [{ voice: "disabled", status: "voice-failed" }] as const, focuses: 1 },
    { name: "restored_submit", finishing: "submit" as const, steps: [{ voice: "restored", status: "idle" }, { voice: "restored", status: "voice-failed" }] as const, focuses: 1 },
    { name: "restored_insert", finishing: "insert" as const, steps: [{ voice: "restored", status: "idle" }, { voice: "restored", status: "voice-failed" }] as const, focuses: 1 },
    { name: "other_input", finishing: "submit" as const, steps: [{ voice: "disabled", status: "idle" }, { voice: "disabled", status: "voice-failed" }] as const, focuses: 0 },
  ])("send_form_when_voice_finished_focus ($name)", ({ finishing, steps, focuses }) => {
    // 準備
    const props = { target: "D-1", loc: null, body: "確認: ", onSubmit: vi.fn(), onInput: vi.fn() };
    const { rerender } = render(<SendForm {...props} status="idle" voice="transcribing" finishing={finishing} />);
    const focused = vi.fn();
    screen.getByRole("textbox").addEventListener("focus", focused);
    // 実行
    steps.forEach((step) => { rerender(<SendForm {...props} {...step} />); });
    // 検証
    expect(focused).toHaveBeenCalledTimes(focuses);
  });

  // 残っている録音の失敗の理由を、案内の代わりに出す（異常系）
  test.each([
    { status: "voice-failed" as const, detail: "失敗の理由", message: "失敗の理由" },
    { status: "empty" as const, detail: null, message: "コメントを入れてから追加してください。" },
  ])("send_form_when_restored_failed ($status)", ({ status, detail, message }) => {
    // 準備と実行
    render(<SendForm target="D-1" loc={null} body="" status={status} detail={detail} voice="restored" elapsed={42} onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 検証
    expect(screen.getByRole("status")).toHaveTextContent(message);
    expect(screen.queryByText(/残っている録音（0:42）/)).toBeNull();
    expect(voiceButtonNames()).toEqual(["残っている録音を破棄", "挿入", "レビューに追加"]);
  });

  // 残っている録音の入力欄で、破棄の確認と終え方の 2 つを出す（正常系）
  test.each([
    { name: "discard", clicks: ["残っている録音を破棄", "録音を破棄"], cancels: 1, done: [] },
    { name: "keep", clicks: ["残っている録音を破棄", "キャンセル"], cancels: 0, done: [] },
    { name: "insert", clicks: ["挿入"], cancels: 0, done: [["insert"]] },
    { name: "submit", clicks: ["レビューに追加"], cancels: 0, done: [["submit"]] },
  ])("send_form_when_restored ($name)", async ({ clicks, cancels, done }) => {
    // 準備
    const onVoiceCancel = vi.fn();
    const onVoiceDone = vi.fn();
    render(<SendForm target="D-1" loc={null} body="確認: " status="idle" voice="restored" elapsed={42} onVoiceCancel={onVoiceCancel} onVoiceDone={onVoiceDone} onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 実行
    for (const name of clicks) await userEvent.click(await screen.findByRole("button", { name }));
    // 検証
    expect(screen.getByText(/残っている録音（0:42）があります。/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "一時停止" })).toBeNull();
    expect(onVoiceCancel).toHaveBeenCalledTimes(cancels);
    expect(onVoiceDone.mock.calls).toEqual(done);
  });

  // CLAUDE.md への入力の見出しはファイル名へのコメントにする（正常系）
  test.each([
    { target: "local-rule", targetName: undefined, file: "CLAUDE.local.md" },
    { target: "claude-md:/a/x.md", targetName: "rules.md", file: "rules.md" },
  ])("send_form_when_claude_md ($target)", ({ target, targetName, file }) => {
    // 準備と実行
    render(<SendForm target={target} {...(targetName === undefined ? {} : { targetName })} loc={null} body="" status="idle" onSubmit={vi.fn()} onInput={vi.fn()} />);
    // 検証
    expect(document.body).toHaveTextContent(`${file} へのコメント`);
    expect(document.body).not.toHaveTextContent(target);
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
  const drawnLevels = (): unknown[] => vi.mocked(drawWave).mock.calls.map(([input]) => input.levels);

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
