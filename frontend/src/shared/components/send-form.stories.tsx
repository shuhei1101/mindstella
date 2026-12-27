// コメントの入力のストーリー（部品設計『コメントの入力.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, screen, userEvent, within } from "storybook/test";

import { useState, type ComponentProps } from "react";

import { SendForm, type VoicePhase } from "@/shared/components/send-form";


const meta = {
  title: "Shared/SendForm",
  component: SendForm,
  args: { target: null, loc: null, body: "", status: "idle", onSubmit: fn(), onInput: fn(), onVoiceStart: fn(), onVoiceCancel: fn(), onVoicePause: fn(), onVoiceResume: fn(), onVoiceDone: fn(), onVoiceBlocked: fn(), onClearLoc: fn(), onCopyBody: fn() },
} satisfies Meta<typeof SendForm>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 入力欄が空。本文と線で区切って下端に配置し、ラベル「{ID} へのコメント」を常に見せる */
export const Idle: Story = { args: { target: "D-022" } };

/** 入力中。入力欄にマーカーの色の輪 */
export const Typing: Story = {
  args: { target: "D-022", body: "案 A にする" },
  play: ({ canvasElement }) => {
    canvasElement.querySelector("textarea")?.focus({ focusVisible: true });
  },
};

/** 本文の箇所を添えた。入力欄の上に「本文」と選んだ文を出し、× で解除できる */
export const WithBodyLocation: Story = { args: { target: "A-005", loc: { kind: "body", quote: "受け取る人へ渡す構造", prefix: "箇所を", suffix: "にする。" } } };

/** ローカルルールへのコメント。ラベルは「CLAUDE.local.md へのコメント」 */
export const LocalRule: Story = { args: { target: "local-rule" } };

/** ワークスペースルールへのコメントで、本文の箇所を添えた。ラベルは「CLAUDE.md へのコメント」 */
export const WorkspaceRule: Story = { args: { target: "workspace-rule", loc: { kind: "body", quote: "ID は等幅で出す", prefix: "", suffix: "。" } } };

/** CLAUDE.md が取り込むファイルへのコメント。ラベルは「coding-rules.md へのコメント」 */
export const ImportedClaudeMd: Story = { args: { target: "claude-md:/home/u/repo/docs/coding-rules.md", targetName: "coding-rules.md" } };

/** 値の箇所を添えた。箇所の名前にキーの名前を出し、選んだ文は 3 行までにして末尾を省く */
export const WithValueLocation: Story = { args: { target: "D-022", loc: { kind: "value", key: "options[C].cons", prefix: "", suffix: "", quote: "表の密度が下がる。表の列を詰めて並べるため、1 行に出せる項目の数が減り、ID と状態の列が画面の外へ押し出される。狭い幅では横に送らないと読めない列が増え、比べるのに手間がかかる" }, body: "ここは別の言い方にしたい" } };

/** 溜めている。入力欄を書き換えられなくし、ボタンを押せなくする。1 秒を超えたら「レビューに追加」に回るマーカーを重ね、結果の行に「レビューに追加しています」を出す */
export const Saving: Story = { args: { target: "D-022", body: "案 A にする", status: "saving" } };

/** 溜めた（音声入力を「レビューに追加」で終えた後も同じ）。入力欄を空にし、「レビューに追加しました（レビュー中 3 件）。」を出す。入力を始めたら削除する */
export const Saved: Story = { args: { target: "D-022", status: "saved", count: 3 } };

/** 本文が空で溜めようとした。入力欄の枠線の全体とマーカーを要見直しの赤（`--st-review`）、「コメントを入れてから追加してください。」を本文の文字色で出す。ボタンは押せるまま */
export const Empty: Story = { args: { target: "D-022", status: "empty" } };

/** サーバーに届かなかった。本文を残し、「レビューに追加できませんでした。サーバーが止まっています。起動スクリプトで再起動し、画面を再読み込みしてから追加してください。」と、コピーのアイコンだけのボタン（読み上げの名前とツールチップは「本文をコピー」）を出す */
export const FailedUnreachable: Story = { args: { target: "D-022", body: "案 A にする", status: "failed" } };

/** サーバーが溜めなかった理由を返却した。本文を残し、「レビューに追加できませんでした。{理由}」を出す（本文のコピーのボタンは出さない） */
export const FailedDetail: Story = { args: { target: "A-005", body: "ここは言い換える", status: "failed", detail: "選んだ文が本文にありません" } };

/** 長文。8 行を超えたら入力欄の中をスクロールする */
export const Long: Story = { args: { target: "D-022", body: "案 A にする。\n理由: 読み返す画面なので、表と数値を長く読んでも疲れない無彩色の骨格がよい。\n印の色は 1 色に絞る。\n状態の色は状態の表示だけに使う。\nB のカード中心は一覧が長くなると縦に伸びる。\nC のダークは明暗の切り替えで足りる。\nトップバーは暗い帯にしておきたい。\nID の等幅は残す。\n以上。" } };

/** 項目を指さないコメント（コメントの一覧の新規スレッドの入力）。見出しを出さず、入力欄と「レビューに追加」だけにする。名前「項目を指さないコメント」は読み上げにだけ持つ */
export const NoTarget: Story = { args: {  } };

/** 幅 390px。左右の余白をパネルの本文に合わせる。部品の幅によらず入力欄と「レビューに追加」を 1 行に並べ、結果は入力欄の下に幅いっぱいで出す */
export const Narrow: Story = { args: { target: "A-005", loc: { kind: "body", quote: "受け取る人へ渡す構造", prefix: "箇所を", suffix: "にする。" }, body: "案 A にする", status: "failed" } };

/** 項目を指さないコメントを畳んだ状態。読み上げのラベルと 1 行の入力欄だけを出す */
export const NoTargetCollapsed: Story = { args: { collapsed: true } };

/** 項目を指さないコメントを狭い幅で広げた状態。入力欄と「レビューに追加」を出す */
export const NoTargetExpanded: Story = { args: { collapsed: false, body: "全体に目を通した" } };

/** 閉じた。「{ID} へのコメント」の 1 行と、右端の ^ の開閉のボタン（コメントの入力を開く）だけを出す。入力欄・添えた箇所・結果・「レビューに追加」は出さない */
export const Closed: Story = { args: { target: "D-022", open: false } };

/** 下書きを残して閉じた。「{ID} へのコメント」の右に鉛筆のアイコンと「下書き」を出す */
export const ClosedWithDraft: Story = { args: { target: "D-022", body: "案 A にする", open: false } };

/** 録音中。マイクと「レビューに追加」の位置に、左から一時停止・✓ の「挿入」（枠のみ）・「レビューに追加」（塗り）を配置し、結果の行に失敗の色の丸と経過の時間だけを出す（丸は点滅させない）。入力欄の中身とカーソルの位置を残したまま入力欄を隠してキーボードの入力を受け付けず、同じ場所・同じ大きさに `levels` の縦の棒の波形を出す（新規の音量を右端に追加し、枠からはみ出した古い棒は左で切る。録音を始めてから終えるまで、棒の幅と間隔は変えない） */
export const Recording: Story = { args: { target: "D-022", voice: "recording", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** 「レビューに追加」を押した後の文字起こし中。3 つのボタンを押せなくし、「レビューに追加」の位置と結果の行に回るマーカーだけを出す。入力欄は読み取りだけ */
export const Transcribing: Story = { args: { target: "D-022", voice: "transcribing", finishing: "submit", body: "確認: " } };

/** 「挿入」を押した後の文字起こし中。回るマーカーは「挿入」の位置に出す */
export const TranscribingInsert: Story = { args: { target: "D-022", voice: "transcribing", finishing: "insert", body: "確認: " } };

/** 打ちかけがある録音中。入力欄の「確認: 」とカーソルの位置を残したまま波形に替え、録音を終えたら入力欄に戻して、文字起こしの結果をカーソルの位置へ挿入する */
export const RecordingWithDraft: Story = { args: { target: "D-022", voice: "recording", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65], body: "確認: " } };

/** 入力欄へ挿入した。カーソルは挿入した文字の後ろで、「文字起こしの結果を挿入しました。」 */
export const Inserted: Story = { args: { target: "D-022", status: "inserted", body: "確認: 案 A にする" } };

/** 文字起こしのサービスが起動していない。マイクのボタンを押せない見た目にし、ホバーとフォーカスで理由のツールチップを出す。「レビューに追加」は押せるまま */
export const VoiceDisabled: Story = { args: { target: "D-022", voice: "disabled", voiceReason: "文字起こしのサービスが起動していないため、音声で入力できません。" } };

/** 文字起こしのサービスが音声の受け付けに対応していない。押せない理由のツールチップ */
export const VoiceUnsupported: Story = { args: { target: "D-022", voice: "disabled", voiceReason: "文字起こしのサービスが音声の受け付けに対応していないため、音声で入力できません。" } };

/** ブラウザがマイクを使用できない（HTTPS でない経路から外部の端末で開いた）。押せない理由のツールチップ */
export const VoiceNoMicrophone: Story = { args: { target: "D-022", voice: "disabled", voiceReason: "このページではマイクを使用できません。HTTPS か localhost の URL で開いてください。" } };

/** 文字起こしに失敗した。入力欄の中身を残し、元のボタンに戻して理由を結果の行に出す */
export const VoiceFailed: Story = { args: { target: "D-022", status: "voice-failed", detail: "文字起こしできませんでした。もう一度お試しください。", body: "案 B も見たい" } };

/** マイクの許可を拒否した。録音を始めず、許可が要ることを結果の行に出す */
export const VoiceDenied: Story = { args: { target: "D-022", status: "voice-failed", detail: "マイクを使用できませんでした。ブラウザの設定でこのページのマイクを許可してください。" } };

/** 最も狭い幅（320px）の録音中。3 つのボタンはマイクと「レビューに追加」と同じ大きさで、入力欄の右に並んだまま収まる。`levels` の 80 本の棒は波形のブロックを超え、古い棒を左で切っても、棒の幅と間隔は `Recording` と変わらない */
export const RecordingNarrow: Story = { args: { target: "D-022", voice: "recording", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65, 0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** 文字起こしはできたが、レビュー中に追加できなかった。挿入した全文を入力欄に残す */
export const VoiceAddFailed: Story = { args: { target: "D-022", status: "voice-failed", detail: "レビューに追加できませんでした。文字起こしの結果は入力欄に残しています。", body: "確認: 案 A にする" } };

/** ほかの入力欄で録音中・文字起こし中。マイクのボタンを押せない見た目にし、キーボードの入力と「レビューに追加」はできる */
export const VoiceBusy: Story = { args: { target: "D-022", voice: "disabled", voiceReason: "ほかの入力欄で音声入力中のため、音声で入力できません。", body: "D-2 も確認" } };

/** 一時停止中。経過の時間と波形を止めて波形を薄くし、結果の行に一時停止のアイコンと止まった経過の時間を出す。一時停止の位置を「再開」にし、その左に「録音を取り消す」を追加して、「挿入」「レビューに追加」と 4 つ並べる */
export const Paused: Story = { args: { target: "D-022", voice: "paused", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** 最も狭い幅（320px）の一時停止中。4 つのボタンは入力欄の右に並んだまま、波形の幅だけが縮む */
export const PausedNarrow: Story = { args: { target: "D-022", voice: "paused", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** 録音の取り消しの確認。「録音を取り消す」を押すと、取り消すかを確認するモーダルを出し、「キャンセル」にフォーカスを移す。外側の押下では閉じない */
export const CancelConfirm: Story = {
  args: { target: "D-022", voice: "paused", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] },
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getByRole("button", { name: "録音を取り消す" }));
    await expect(await screen.findByRole("dialog", { name: "録音を取り消しますか" })).toBeVisible();
  },
};

/** 読み込み直した後に、この入力欄の残っている録音がある。結果の行に録音の長さを出し、「残っている録音を破棄」と「挿入」「レビューに追加」を並べる */
export const Restored: Story = { args: { target: "D-022", voice: "restored", elapsed: 42 } };

/** 残っている録音の文字起こしに失敗した。録音とボタンを残し、案内の代わりに理由を出す */
export const RestoredFailed: Story = { args: { target: "D-022", voice: "restored", elapsed: 42, status: "voice-failed", detail: "文字起こしできませんでした。もう一度お試しください。" } };

/** 残っている録音の破棄の確認。ごみ箱を押すと確認のモーダルを出す */
export const RestoredDiscardConfirm: Story = {
  args: { target: "D-022", voice: "restored", elapsed: 42 },
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getByRole("button", { name: "残っている録音を破棄" }));
    await expect(await screen.findByRole("dialog", { name: "残っている録音を破棄しますか" })).toBeVisible();
  },
};

/** 残っている録音があるうちは、ほかの入力欄のマイクのボタンを押せない */
export const VoiceBlockedByRestored: Story = { args: { target: "D-023", voice: "disabled", voiceReason: "残っている録音があるため、新しく録音できません。先に文字起こしするか破棄してください。" } };

/** 一時停止・再開を自分の状態に持つ台（押した後のフォーカスを確かめる） */
const PauseStage = (props: ComponentProps<typeof SendForm>) => {
  const [voice, setVoice] = useState<VoicePhase>("recording");
  return <SendForm {...props} voice={voice} onVoicePause={() => { setVoice("paused"); }} onVoiceResume={() => { setVoice("recording"); }} />;
};

/** 押した位置にフォーカスが残る確認の手順。一時停止を押したら一時停止の位置のボタンへ、再開を押したら一時停止へフォーカスが残る */
const checkPauseFocus = async (canvasElement: HTMLElement): Promise<void> => {
  const canvas = within(canvasElement);
  await userEvent.click(canvas.getByRole("button", { name: "一時停止" }));
  await expect(document.activeElement).toBe(canvas.getByRole("button", { name: "再開" }));
  await userEvent.click(canvas.getByRole("button", { name: "再開" }));
  await expect(document.activeElement).toBe(canvas.getByRole("button", { name: "一時停止" }));
};

/** 一時停止・再開を押しても、押した位置にフォーカスが残る */
export const PauseResumeFocus: Story = {
  args: { target: "D-022", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] },
  render: (args) => <PauseStage {...args} />,
  play: async ({ canvasElement }) => checkPauseFocus(canvasElement),
};
