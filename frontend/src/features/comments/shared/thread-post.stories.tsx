// スレッドの書き込みのストーリー（部品設計『スレッドの書き込み.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState, type ComponentProps } from "react";
import { fn } from "storybook/test";

import { ThreadPost } from "@/features/comments/shared/thread-post";

import classes from "./thread-post.stories.module.css";


/** ID から名前を引く関数 */
const lookup =
  (names: Record<string, string>) =>
  (id: string): string | null =>
    names[id] ?? null;

/** 保持の記録の日時 */
const KEPT_AT = "2026-12-20T04:36:00+00:00";

/** 改行で 8 行の理由 */
const LONG_REASON = "利用者が後で参照する一覧。\n1. 項目 1\n2. 項目 2\n3. 項目 3\n4. 項目 4\n5. 項目 5\n6. 項目 6\n7. 項目 7";

/** レビュー中の返信の開閉を押した結果を自分の状態に持つ台 */
const PostStage = (props: ComponentProps<typeof ThreadPost>) => {
  const [open, setOpen] = useState(props.open ?? false);
  return (
    <ThreadPost
      {...props}
      open={open}
      onToggle={({ id, open: next }) => {
        props.onToggle?.({ id, open: next });
        setOpen(next);
      }}
    />
  );
};

const meta = {
  title: "Comments/ThreadPost",
  component: ThreadPost,
  render: (args) => <PostStage {...args} />,
  args: { onOpenItem: fn(), onEditStart: fn(), onEditSubmit: fn(), onEditCancel: fn(), onRemove: fn(), onOpenChangeSet: fn(), onToggle: fn() },
} satisfies Meta<typeof ThreadPost>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 利用者の書き込み。右寄せにし、頭に「あなた」と日時 */
export const UserPost: Story = { args: { post: {"id": "TH-1-1", "author": "user", "body": "D-12 は案 B にしたい。失敗したら写しから戻せるなら十分", "created": "2026-10-12T01:20:00+00:00"}, titles: lookup({"D-12": "移し替えが途中で失敗したときの扱い"}) } };

/** AI の書き込み。左寄せにして面の色を変え、頭に「AI」と日時。本文の中の記録にある項目の ID（D-12・T-14）はその項目を開くリンク、改行は保つ */
export const AiPost: Story = { args: { post: {"id": "TH-1-2", "author": "ai", "body": "D-12 を案 B（写しから戻す）で決定にしました。\n戻す手順を書くタスクを T-14 に足しています。", "created": "2026-10-12T01:24:00+00:00"}, titles: lookup({"D-12": "移し替えが途中で失敗したときの扱い", "T-14": "移し替えの失敗の扱いを書く"}) } };

/** 本文のスレッドの ID（TH-2）と書き込みの ID（TH-2-3）はリンク（`title` にスレッドのタイトル）、記録に無い TH-99 は文字のまま出す */
export const ThreadIdLinks: Story = {
  args: {
    post: {"id": "TH-1-4", "author": "ai", "body": "続きは TH-2 で話します。案の比較は TH-2-3 にまとめています。TH-99 は存在しません。", "created": "2026-10-12T02:10:00+00:00"},
    threadTitles: (threadId: string) => (threadId === "TH-2" ? { title: "トップバーの見直し", status: "open", posts: ["TH-2-1", "TH-2-2", "TH-2-3"] } : null),
    onOpenThread: fn(),
  },
};

/** 本文の中の記録に無い ID（D-99）は文字のまま出す */
export const UnknownId: Story = { args: { post: {"id": "TH-6-1", "author": "ai", "body": "D-99 は D-12 と重なっているので消してよいですか。", "created": "2026-10-12T03:10:00+00:00"}, titles: lookup({"D-12": "移し替えが途中で失敗したときの扱い"}) } };

/** 利用者がクローズにした記録。枠の無い 1 行にチェックのマーカー・「あなたがクローズにしました」・日時、次の行に理由 */
export const ClosedEvent: Story = { args: { event: {"kind": "closed", "author": "user", "reason": "config.yaml に書くと分かった", "created": "2026-10-12T02:10:00+00:00"} } };

/** 利用者が理由を書き込まずにオープンに戻した記録。戻すマーカーと「あなたがオープンに戻しました」・日時の 1 行だけ */
export const ReopenedEvent: Story = { args: { event: {"kind": "reopened", "author": "user", "reason": null, "created": "2026-10-12T00:29:00+00:00"} } };

/** AI がクローズにした記録。作成者を「AI が」にする */
export const AiClosedEvent: Story = { args: { event: {"kind": "closed", "author": "ai", "reason": "了解を受けた", "created": "2026-10-12T04:36:00+00:00"} } };

/** AI がオープンに戻した記録。「AI がオープンに戻しました」と理由 */
export const AiReopenedEvent: Story = { args: { event: {"kind": "reopened", "author": "ai", "reason": "質問に答えるため", "created": "2026-10-12T02:50:00+00:00"} } };

/** AI が理由つきで保持した記録。枠の無い 1 行に塗ったブックマークのアイコン・「AI が保持しました」・日時、次の行に理由 */
export const KeepEvent: Story = { args: { event: { kind: "keep", author: "ai", reason: "利用者が後で参照する一覧", created: KEPT_AT } } };

/** 利用者が保持した記録。「あなたが保持しました」と日時の 1 行だけ */
export const UserKeepEvent: Story = { args: { event: { kind: "keep", author: "user", reason: null, created: KEPT_AT } } };

/** 改行で 8 行の理由を持つ記録。5 行分までを出し、理由の下の行に下向きのアイコンと「続きを表示」を出す */
export const LongReasonEvent: Story = { args: { event: { kind: "keep", author: "ai", reason: LONG_REASON, created: KEPT_AT } } };

/** 開いた理由。全文を出し、理由の下の行に上向きのアイコンと「折りたたむ」を出す */
export const LongReasonEventOpened: Story = { args: { event: { kind: "keep", author: "ai", reason: LONG_REASON, created: KEPT_AT }, open: true } };

/** 幅 390px で、改行も空白も無い 400 文字の理由を持つ記録。行の幅で折り返して 5 行までに畳み、横にはみ出さない */
export const LongUnbrokenReasonNarrow: Story = {
  args: { event: { kind: "keep", author: "ai", reason: `https://example.com/${"a".repeat(380)}`, created: KEPT_AT } },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** レビュー中の返信。利用者の書き込みと同じく右寄せにし、破線の枠線と頭に「レビュー中」のマーカー、右上に「修正」「削除」を出す。日時は出さない */
export const Pending: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "了解。T-14 は今週中に書いてほしい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, titles: lookup({"T-14": "移し替えの失敗の扱いを書く"}) } };

/** レビュー中の返信の修正・削除の反映を待っている。「修正」「削除」を押せなくし、1 秒を超えたら押したボタンの上に回るマーカーを出す */
export const PendingBusy: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "了解。T-14 は今週中に書いてほしい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, busy: true } };

/** レビュー中の返信を書き換えている。本文の代わりに書き換えの入力欄と「キャンセル」「修正」を出し、「修正」「削除」のアイコンは出さない */
export const PendingEditing: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "了解。T-14 は今週中に書いてほしい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true } };

/** 修正の入力で録音中。入力欄を波形に替え、「キャンセル」「修正」の位置に、左から一時停止・✓ の「挿入」・「修正」（文字起こしして修正まで済ませる）を並べ、下に経過の時間 */
export const PendingEditingRecording: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, voice: "recording", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** 修正の入力で「修正」を押した後の文字起こし中。入力欄は書き換えられず、3 つのボタンを押せなくし、「修正」に回るマーカーを重ねる */
export const PendingEditingTranscribing: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, voice: "transcribing", finishing: "submit" } };

/** 修正の入力で「挿入」を押した後の文字起こし中。3 つのボタンを押せなくし、「挿入」の位置に回るマーカーを出す */
export const PendingEditingTranscribingInsert: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, voice: "transcribing", finishing: "insert" } };

/** 読み込み直した後に、修正の入力の残っている録音がある。「残っている録音を破棄」と「挿入」「修正」を並べる */
export const PendingEditingRestored: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, voice: "restored", elapsed: 42 } };

/** 修正の入力の残っている録音の文字起こしに失敗した。録音とボタンを残し、案内の代わりに理由を出す */
export const PendingEditingRestoredFailed: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, voice: "restored", elapsed: 42, voiceStatus: "voice-failed", voiceDetail: "文字起こしできませんでした。もう一度お試しください。" } };

/** 修正の入力へ文字起こしの結果を挿入した。修正は「修正」を押して確定する */
export const PendingEditingInserted: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, editBody: "確認: 案 A にするでよい", voiceStatus: "inserted" } };

/** 修正の入力のマイクを押せない（ほかの入力欄で録音中）。押すと理由のツールチップ */
export const PendingEditingVoiceDisabled: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, voice: "disabled", voiceReason: "ほかの入力欄で音声入力中のため、音声で入力できません。" } };

/** 書き換えを保てなかった。入力を残し、マーカーのアイコンと理由を出す */
export const PendingEditFailed: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "了解。T-14 は今週中に書いてほしい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, editError: "サーバーが止まっています。再起動してから修正してください。" } };

/** 幅 390px。利用者と AI の左右の配置は保ち、左右の余白を 32px から 16px に詰める。条件はコメントの一覧のほかの行と同じく画面の幅（720px 以下）で持つ */
export const Narrow: Story = { args: { post: {"id": "TH-4-4", "author": "ai", "body": "T-6 の点検の結果を、版ごとの一覧にした資料 A-9 を足しました。操作の種類は D-15 で決めた 5 つに揃えています。", "created": "2026-10-12T00:41:00+00:00"}, titles: lookup({"T-6": "移し替えの手順の YAML を点検する", "A-9": "#50 スキルの手順を直す", "D-15": "手順の YAML で使える操作の種類"}) } };

/** AI の書き込みの中のまとまりのリンク。「A-14 の手引きの書き直し」だけが色の付いた文字と下線のリンクで、中の A-14 はボタンにしない。リンクの外の A-14・D-12 は項目を開くボタン。`[旧手引き](#diff=V-99)` はリンクにせず「旧手引き」だけを出す */
export const ChangeSetLink: Story = { args: { post: {"id": "TH-1-2", "author": "ai", "body": "A-14 の手引きを書き直しました。直したところは [A-14 の手引きの書き直し](#diff=V-6) で見られます。\n表の行の消し方は D-12 で決めたとおりにしています。\n前に相談した版は [古い手引き](#diff=V-99) にありましたが、保持する回数を超えて消えています。", "created": "2026-10-12T01:24:00+00:00"}, titles: lookup({"A-14": "プレビューの差分の読み方（手引き）", "D-12": "移し替えが途中で失敗したときの扱い"}), changeSets: lookup({"V-6": "A-14 の手引きを書き直す"}) } };

/** 利用者の書き込みの中の、まとまりのリンクにしない記載方法。`[since から](#diff=since)`・`[ハッシュの例](#tab=docs)` はリンクにせず文言だけを出し、`[その他](#tab=docs&id=A-11&diff=V-5)` は `diff` だけを読み込んでリンクにする */
export const ChangeSetLinkNotLinked: Story = { args: { post: {"id": "TH-1-3", "author": "user", "body": "[since から](#diff=since) と [ハッシュの例](#tab=docs) は押せなくてよい。[その他](#tab=docs&id=A-11&diff=V-5) は押せる", "created": "2026-10-12T01:31:00+00:00"}, changeSets: lookup({"V-5": "A-11 の段落を直す"}) } };

/** レビュー中の返信の中のまとまりのリンク。破線の枠線の中でも同じ見た目のリンクにする */
export const PendingChangeSetLink: Story = { args: { pending: {"id": "C-44", "thread": "TH-1", "target": null, "body": "[A-14 の手引きの書き直し](#diff=V-6) で消した表の行は戻してほしい。T-14 にも関わる", "created": "2026-10-12T05:20:00+00:00", "loc": null}, titles: lookup({"T-14": "移し替えの失敗の扱いを書く"}), changeSets: lookup({"V-6": "A-14 の手引きを書き直す"}) } };

/** 長い文言のまとまりのリンク。行の中で書き込みの幅で折り返す */
export const ChangeSetLinkLong: Story = { args: { post: {"id": "TH-2-1", "author": "ai", "body": "A-11 の段落を [設定のパネルの画面の流れのうち、既定として保存するまでの段落と確かめのダイアログの説明](#diff=V-5) のとおりに直しました。", "created": "2026-10-12T04:02:00+00:00"}, titles: lookup({"A-11": "設定のパネルの画面の流れ（モック）"}), changeSets: lookup({"V-5": "A-11 の段落を直す"}) } };

/** AI の書き込みの Markdown。見出しは `h2`、表は `table`、`python` のコードは言語の札とコピーのボタンを持つ `pre`、`mermaid` は図、`> [!NOTE]` は「補足」の囲みで描かれ、記法の文字は出ない。段落の中の D-1 は項目を開くボタン。生の HTML の `onerror` は取り除かれて動かない */
export const MarkdownPost: Story = { args: { post: {"id": "TH-1-1", "author": "ai", "body": "## 比べた結果\n\nD-1 は案 A が合う。\n\n| 案 | 結果 |\n| --- | --- |\n| A | 成立 |\n\n```python\nprint(\"ok\")\n```\n\n```mermaid\nflowchart LR\n  A --> B\n```\n\n> [!NOTE]\n> 案 B は試していない。\n\n<img src=\"x\" alt=\"無害化の確認の画像\" onerror=\"window.injected = true\">", "created": "2026-10-12T01:24:00+00:00"}, titles: lookup({"D-1": "描画のライブラリ"}) } };

/** レビュー中の返信の Markdown。破線の枠線の中で「起票してよい」を太字（`strong`）で描き、`**` は出ない */
export const PendingMarkdown: Story = { args: { pending: {"id": "C-45", "thread": "TH-1", "target": null, "body": "**起票してよい**", "created": "2026-10-12T05:30:00+00:00", "loc": null} } };

/** 改行で 8 行のレビュー中の返信。行の高さの 5 行分までを出し、本文の下の行に下向きのマーカーと「続きを表示」を出す */
export const PendingFolded: Story = { args: { pending: {"id": "C-61", "thread": "TH-1", "target": null, "body": "挙げてもらった点に、優先する順を付けました。\n1. 概要のタイルの並びが毎回変わる\n2. 検討事項の表で列の幅が狭い\n3. タスクのボードで完了の列が長い\n4. 資料のカードの日付が読みにくい\n5. 用語集の別名の列が狭い\n6. 詳細パネルの本文の図が小さい\n7. 変更履歴の時点の並びが分かりにくい", "created": "2026-11-04T05:10:00+00:00", "loc": null} } };

/** 開いたレビュー中の返信。全文を出し、本文の下の行に上向きのマーカーと「折りたたむ」を出す（`aria-expanded="true"`） */
export const PendingOpened: Story = { args: { pending: {"id": "C-61", "thread": "TH-1", "target": null, "body": "挙げてもらった点に、優先する順を付けました。\n1. 概要のタイルの並びが毎回変わる\n2. 検討事項の表で列の幅が狭い\n3. タスクのボードで完了の列が長い\n4. 資料のカードの日付が読みにくい\n5. 用語集の別名の列が狭い\n6. 詳細パネルの本文の図が小さい\n7. 変更履歴の時点の並びが分かりにくい", "created": "2026-11-04T05:10:00+00:00", "loc": null}, open: true } };

/** 改行で 8 行の AI の書き込み。送信した書き込みは畳まず全文を出し、「続きを表示」を出さない */
export const LongAiPost: Story = { args: { post: {"id": "TH-1-2", "author": "ai", "body": "見直して気になった点を挙げます。\n1. 概要のタイルの並びが毎回変わる\n2. 検討事項の表で列の幅が狭い\n3. タスクのボードで完了の列が長い\n4. 資料のカードの日付が読みにくい\n5. 用語集の別名の列が狭い\n6. 詳細パネルの本文の図が小さい\n7. 変更履歴の時点の並びが分かりにくい", "created": "2026-11-04T01:24:00+00:00"} } };

/** 改行で 8 行の AI の書き込みで、最新ではない（`fold` が真）。行の高さの 5 行分までを出し、本文の下の行に下向きのアイコンと「続きを表示」を出す */
export const LongAiPostFolded: Story = { args: { post: {"id": "TH-1-2", "author": "ai", "body": "見直して気になった点を挙げます。\n1. 概要のタイルの並びが毎回変わる\n2. 検討事項の表で列の幅が狭い\n3. タスクのボードで完了の列が長い\n4. 資料のカードの日付が読みにくい\n5. 用語集の別名の列が狭い\n6. 詳細パネルの本文の図が小さい\n7. 変更履歴の時点の並びが分かりにくい", "created": "2026-11-04T01:24:00+00:00"}, fold: true } };

/** 最新ではない AI の書き込みを開いた。全文を出し、本文の下の行に上向きのアイコンと「折りたたむ」を出す（`aria-expanded="true"`） */
export const LongAiPostOpened: Story = { args: { post: {"id": "TH-1-2", "author": "ai", "body": "見直して気になった点を挙げます。\n1. 概要のタイルの並びが毎回変わる\n2. 検討事項の表で列の幅が狭い\n3. タスクのボードで完了の列が長い\n4. 資料のカードの日付が読みにくい\n5. 用語集の別名の列が狭い\n6. 詳細パネルの本文の図が小さい\n7. 変更履歴の時点の並びが分かりにくい", "created": "2026-11-04T01:24:00+00:00"}, fold: true, open: true } };

/** 3000 文字を超える書き込みと、改行の無い長い URL を持つ書き込み。本文はカードの幅で折り返し（URL も折り返す）、カードの外へはみ出さない */
export const LongUnbrokenText: Story = {
  args: {
    post: {
      id: "TH-1-9",
      author: "user",
      body: `${"長い書き込みの文です。".repeat(320)}\nhttps://example.com/${"very-long-path-segment-without-breaks-".repeat(12)}end`,
      created: "2026-10-12T03:00:00+00:00",
    },
  },
  render: (args) => (
    <div className={classes.narrow}>
      <PostStage {...args} />
    </div>
  ),
};

/** 画面の幅を超える列の多い表を持つ書き込み。表は表の部品の中だけで横にスクロールし、カード・パネルは横にスクロールしない */
export const WideTablePost: Story = {
  args: {
    post: {
      id: "TH-1-10",
      author: "ai",
      body: ["| ID | 名前 | 状態 | 担当 | 期限 | 優先度 | 種類 | 補足 | 関連 | 作成日 |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |", "| D-1 | 保存の方式 | 未決定 | 利用者 | 2026-11-30 | 高 | 検討事項 | ファイルに書くか DB に書くか | T-1・T-2 | 2026-11-01 |"].join("\n"),
      created: "2026-10-12T03:05:00+00:00",
    },
  },
  render: (args) => (
    <div className={classes.narrow}>
      <PostStage {...args} />
    </div>
  ),
};

/** 修正の入力の一時停止中。録音のボタンは 1 行の入力欄と同じ高さにする */
export const PendingEditingPaused: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, voice: "paused", elapsed: 12, levels: [0.25, 0.4, 0.7, 0.55, 0.9, 0.6, 0.35, 0.8, 1, 0.65] } };

/** 「修正」で録音を終え、文字起こしはできたが書き込みを修正できなかった。挿入した全文を入力欄に残し、理由を出す */
export const PendingEditingVoiceEditFailed: Story = { args: { pending: {"id": "C-43", "thread": "TH-1", "target": null, "body": "確認: でよい", "created": "2026-10-12T05:14:00+00:00", "loc": null}, editing: true, editBody: "確認: 案 A にするでよい", voiceStatus: "voice-failed", voiceDetail: "修正できませんでした。文字起こしの結果は入力欄に残しています。" } };
