// 書き込みの修正の入力のストーリー（入力・最大長・空白のみ・応答待ち・失敗・音声入力）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState, type ComponentProps } from "react";
import { expect, fn, userEvent, within } from "storybook/test";

import { ReviewEditForm } from "@/shared/components/review-edit-form";

/** 本文の最大の文字数 */
const MAX_BODY_LENGTH = 10_000;

/** 録音中の音量の並び */
const LEVELS = [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65];

/** 入力した中身を自分の状態に持つ台 */
const EditStage = (props: ComponentProps<typeof ReviewEditForm>) => {
  const [body, setBody] = useState(props.body);
  return (
    <ReviewEditForm
      {...props}
      body={body}
      onBodyChange={(next) => {
        props.onBodyChange(next);
        setBody(next);
      }}
    />
  );
};

const meta = {
  title: "Shared/ReviewEditForm",
  component: ReviewEditForm,
  render: (args) => <EditStage {...args} />,
  args: { id: "C-1", label: "D-2 へのコメント", body: "案 A にする", voice: "idle", onBodyChange: fn(), onSubmit: fn(), onCancel: fn(), onVoiceStart: fn(), onVoiceCancel: fn(), onVoicePause: fn(), onVoiceResume: fn(), onVoiceDone: fn(), onVoiceBlocked: fn() },
} satisfies Meta<typeof ReviewEditForm>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 書き換えている。マイク・「キャンセル」・「修正」を並べる */
export const Editing: Story = { args: { body: "了解。T-14 は今週中に書いてほしい" } };

/** 最大長（10000 文字）の本文。入力欄の中でスクロールし、ボタンの位置を変えない */
export const MaxLength: Story = { args: { body: "あ".repeat(MAX_BODY_LENGTH) } };

/** 空白のみで「修正」を押した。「コメントを入れてから修正してください。」を出す */
export const EmptyError: Story = {
  args: { body: "" },
  play: async ({ args, canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(canvas.getByRole("button", { name: "修正" }));
    await expect(await canvas.findByRole("alert")).toHaveTextContent("コメントを入れてから修正してください。");
    await expect(args.onSubmit).not.toHaveBeenCalled();
  },
};

/** 応答を待っている。1 秒を超えたら「修正」の上に回るマーカーを出す */
export const Saving: Story = { args: { saving: true } };

/** 修正できなかった。入力を残し、マーカーのアイコンと理由を出す */
export const Failed: Story = { args: { error: "サーバーが止まっています。再起動してから修正してください。" } };

/** マイクのボタンを押せない。キーボードの入力と「修正」はできる */
export const VoiceDisabled: Story = { args: { voice: "disabled", voiceReason: "ほかの入力欄で音声入力中のため、音声で入力できません。" } };

/** 録音中。入力欄の場所に波形を出し、「一時停止」・「挿入」・「修正」を並べる */
export const Recording: Story = { args: { voice: "recording", elapsed: 12, levels: LEVELS } };

/** 最も狭い幅（320px）の録音中。波形とボタンが、行の幅に収まる */
export const RecordingNarrow: Story = {
  args: { voice: "recording", elapsed: 12, levels: LEVELS },
  parameters: { viewport: { options: { narrowest: { name: "幅 320px", styles: { width: "320px", height: "700px" } } } } },
  globals: { viewport: { value: "narrowest", isRotated: false } },
};

/** 文字起こしの結果を挿入した。入力欄の下に挿入した旨を出す */
export const Inserted: Story = { args: { body: "確認: 案 A にする", voiceStatus: "inserted" } };

/** 文字起こしに失敗した。入力欄の中身を残し、理由を出す */
export const VoiceFailed: Story = { args: { voiceStatus: "voice-failed", voiceDetail: "文字起こしできませんでした。もう一度お試しください。" } };
