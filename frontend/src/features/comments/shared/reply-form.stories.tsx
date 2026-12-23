// 返信の入力のストーリー（部品設計『返信の入力.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { ReplyForm } from "@/features/comments/shared/reply-form";


const meta = {
  title: "Comments/ReplyForm",
  component: ReplyForm,
  args: { thread: "TH-2", body: "", status: "idle", onSubmit: fn(), onInput: fn(), onVoiceStart: fn(), onVoiceCancel: fn(), onVoicePause: fn(), onVoiceResume: fn(), onVoiceDone: fn(), onVoiceBlocked: fn() },
} satisfies Meta<typeof ReplyForm>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 入力欄が空。ラベル「返信」を常に見せ、「レビューに追加」を押せなくする */
export const Empty: Story = { args: { thread: "TH-2" } };

/** 入力中。入力欄にマーカーの色の輪。「レビューに追加」を押せる */
export const Typing: Story = { args: { thread: "TH-2", body: "起票してよい。題は「バージョンの範囲から当てる手順を返すコマンド」に縮めてほしい" } };

/** 溜めている。入力欄を読み取りだけにし、「レビューに追加」を押せなくする。1 秒を超えたら「レビューに追加」に回るマーカーを重ね、結果の行に「レビューに追加しています」を出す */
export const Saving: Story = { args: { thread: "TH-2", body: "起票してよい", status: "saving" } };

/** 溜めた。入力欄を空にし、「レビューに追加しました（レビュー中 3 件）。」を出す。入力を始めたら削除する */
export const Saved: Story = { args: { thread: "TH-2", status: "saved", count: 3 } };

/** サーバーに届かなかった。本文を残し、マーカーのアイコンと「レビューに追加できませんでした。サーバーが止まっています。再起動してから追加してください。」を出す（自動で削除しない） */
export const FailedUnreachable: Story = { args: { thread: "TH-2", body: "起票してよい", status: "failed" } };

/** サーバーが溜めなかった理由を返却した。本文を残し、「レビューに追加できませんでした。{理由}」を出す */
export const FailedDetail: Story = { args: { thread: "TH-5", body: "version は文字列で持つ？", status: "failed", detail: "スレッド TH-5 はクローズです" } };

/** 長文。入力欄は 8 行まで広がり、それより長いと中でスクロールする */
export const Long: Story = { args: { thread: "TH-2", body: "1 行目\n2 行目\n3 行目\n4 行目\n5 行目\n6 行目\n7 行目\n8 行目\n9 行目\n10 行目\n11 行目\n12 行目" } };

/** 幅 390px。部品の幅によらず入力欄と「レビューに追加」を 1 行に並べ、結果は入力欄の下に幅いっぱいで出す */
export const Narrow: Story = { args: { thread: "TH-2", body: "起票してよい", status: "failed" } };

/** 録音中。マイクと「レビューに追加」の位置に、左から一時停止・✓ の「挿入」（枠のみ）・紙飛行機の「送信」（塗り）を配置し、結果の行に失敗の色の丸と経過の時間だけを出す（丸は点滅させない）。入力欄の中身とカーソルの位置を残したまま入力欄を隠してキーボードの入力を受け付けず、同じ場所・同じ大きさに `levels` の縦の棒の波形を出す（新規の音量を右端に追加し、枠からはみ出した古い棒は左で切る。録音を始めてから終えるまで、棒の幅と間隔は変えない） */
export const Recording: Story = { args: { thread: "TH-1", voice: "recording", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** 「送信」を押した後の文字起こし中。3 つのボタンを押せなくし、「送信」の位置と結果の行に回るマーカーだけを出す。入力欄は読み取りだけ */
export const Transcribing: Story = { args: { thread: "TH-1", voice: "transcribing", finishing: "submit", body: "確認: " } };

/** 送信した。入力欄を空にし、元のボタンに戻して「送信し、Claude Code へ入力しました。」 */
export const Sent: Story = { args: { thread: "TH-1", status: "sent", entered: true } };

/** 送信したが Claude Code へ入力しなかった。「送信しました。Claude Code へは入力していません。」 */
export const SentNotEntered: Story = { args: { thread: "TH-1", status: "sent", entered: false } };

/** 入力欄へ挿入した（既定）。カーソルは挿入した文字の後ろで、「文字起こしの結果を挿入しました。」。「レビューに追加」で返信をレビュー中に溜める */
export const Inserted: Story = { args: { thread: "TH-1", status: "inserted", body: "案 A にする" } };

/** 文字起こしのサービスが起動していない。マイクのボタンを押せない見た目にし、ホバーとフォーカスで理由のツールチップを出す。「レビューに追加」は押せるまま */
export const VoiceDisabled: Story = { args: { thread: "TH-1", voice: "disabled", voiceReason: "文字起こしのサービスが起動していないため、音声で入力できません。" } };

/** 文字起こしに失敗した。入力欄の中身を残し、元のボタンに戻して理由を結果の行に出す */
export const VoiceFailed: Story = { args: { thread: "TH-1", status: "voice-failed", detail: "文字起こしできませんでした。もう一度お試しください。", body: "案 B も見たい" } };

/** 読み込み直した後に、返信の入力の残っている録音がある。結果の行に録音の長さを出し、「残っている録音を破棄」と「挿入」「送信」を並べる */
export const Restored: Story = { args: { thread: "TH-1", voice: "restored", elapsed: 42 } };

/** 残っている録音の文字起こしに失敗した。録音とボタンを残し、案内の代わりに理由を出す */
export const RestoredFailed: Story = { args: { thread: "TH-1", voice: "restored", elapsed: 42, status: "voice-failed", detail: "文字起こしできませんでした。もう一度お試しください。" } };

/** 最も狭い幅（320px）の録音中。3 つのボタンはマイクと「レビューに追加」と同じ大きさで、入力欄の右に並んだまま収まる。`levels` の 80 本の棒は波形のブロックを超え、古い棒を左で切っても、棒の幅と間隔は `Recording` と変わらない */
export const RecordingNarrow: Story = { args: { thread: "TH-1", voice: "recording", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** ほかの入力欄で録音中・文字起こし中。マイクのボタンを押せない見た目にし、キーボードの入力と「レビューに追加」はできる */
export const VoiceBusy: Story = { args: { thread: "TH-1", voice: "disabled", voiceReason: "ほかの入力欄で音声入力中のため、音声で入力できません。", body: "D-2 も確認" } };

/** 一時停止中。コメントの入力と同じく、「録音を取り消す」「再開」「挿入」「送信」を並べる */
export const Paused: Story = { args: { thread: "TH-1", voice: "paused", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };
