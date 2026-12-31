// Markdownの本文のストーリー（部品設計『Markdownの本文.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { expect, fn, userEvent, waitFor } from "storybook/test";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { MarkdownBody, type MarkdownBodyProps } from "@/shared/components/markdown-body";
import { loadLibrary } from "@/shared/adapters/libraries";
import { renderDiagrams } from "@/shared/core/body-links";
import { BODY_VIEW_DEFAULT } from "@/shared/core/markdown-decorate";
import { stallLibrary } from "@/testing/stalled-libraries";

import classes from "./markdown-body.stories.module.css";

/** ストーリーの引数 */
type Args = MarkdownBodyProps;

/** 表の行（ID・状態・名前・担当・期限・種別・優先度・説明の 8 列。ピン止めのボタンの幅を除いても本文の幅からはみ出す）を `count` 行分並べた Markdown の表 */
const tableSource = (count: number): string => {
  const rows = Array.from({ length: count }, (_, offset) => {
    const no = String(offset + 1);
    return `| D-${no} | 検討中 | 本文の表の見せ方を決める ${no} | 佐藤 | 2026-10-${no.padStart(2, "0")} | 設計 | 高 | 表は mdmark の表の機能で描き、表が本文の幅に収まらないときは表の中だけで横にスクロールする。 |`;
  });
  return ["| ID | 状態 | 名前 | 担当の部署と氏名 | 対応の期限 | 作業の種別 | 対応の優先度 | 説明 |", "| --- | --- | --- | --- | --- | --- | --- | --- |", ...rows, ""].join("\n");
};

/** 2 列の小さな表 */
const SMALL_TABLE_SOURCE = "| 項目 | 値 |\n| --- | --- |\n| 状態 | 検討中 |\n| 担当 | 佐藤 |\n";

/** 見出しの階層を 3 つ使用し、中身の無い見出しも持つ本文 */
const SECTIONS_SOURCE = ["## 候補", "", "候補の説明です。", "", "### 料金", "", "料金の説明です。", "", "#### 内訳", "", "内訳の説明です。", "", "## まとめ", "", "まとめの説明です。", "", "## 付録", ""].join("\n");

/** 言語を書き込んだコードブロックと、書き込まないコードブロック */
const CODE_SOURCE = [
  "言語を書いたコードブロック。",
  "",
  "```bash",
  "echo hello",
  "ls -la /very/long/path/that/keeps/going/and/going/until/the/line/is/wider/than/the/block/so/it/scrolls/sideways/inside/the/block/instead/of/wrapping/onto/the/next/line/and/breaking/the/layout",
  "```",
  "",
  "言語を書かないコードブロック。",
  "",
  "```",
  "plain text",
  "```",
  "",
].join("\n");

/** Alert の 5 種類と、マーカーの無い引用 */
const CALLOUT_SOURCE = [
  "> [!NOTE]",
  "> 知っておくと理解が早いこと。",
  "",
  "> [!TIP]",
  "> 知っていると楽になること。",
  "",
  "> [!IMPORTANT]",
  "> 進めるのに欠かせないこと。",
  "",
  "> [!WARNING]",
  "> 守らないと壊れること。",
  "",
  "> [!CAUTION]",
  "> 取り返しが付かなくなること。",
  "",
  "> ただの引用です。",
  "",
].join("\n");

/** 埋め込んだ HTML の範囲に配置するチャート（JSON の定義） */
const EMBEDDED_CHART = JSON.stringify({
  type: "bar",
  title: "件数",
  scope: "10 月",
  updated: "2026-10-27",
  x: { label: "窓口", ticks: ["メール", "電話"] },
  y: { label: "件" },
  series: [{ name: "自動返信", points: [10, 20] }],
});

/** 埋め込んだ HTML の範囲に配置する、キー rps のスライダーを持つ操作できる部品（JSON の定義） */
const EMBEDDED_PARAM = JSON.stringify({
  title: "リクエスト数の見積もり",
  knob: { key: "rps", label: "リクエスト数", min: 0, max: 10, step: 1, value: 5 },
  chart: { title: "応答時間", scope: "ピーク時", updated: "2026-10-27", x: { label: "経過", ticks: ["0", "1"] }, y: { label: "ミリ秒", min: 0, max: 100, step: 50 } },
  table: Object.fromEntries(Array.from({ length: 11 }, (_, value) => [String(value), [value * 10, value * 10 + 5]])),
});

/** 範囲の前に見出しと表、範囲の中に見出し・表・チャート・スライダー、範囲の後に見出しを持つ本文 */
const EMBEDDED_SOURCE = [
  "## 前の見出し",
  "",
  SMALL_TABLE_SOURCE,
  "<!-- html -->",
  "```html",
  "<h3>範囲の見出し</h3>",
  "<table><tr><th>項目</th><td>値</td></tr></table>",
  `<mdmark-chart>${EMBEDDED_CHART}</mdmark-chart>`,
  `<mdmark-param>${EMBEDDED_PARAM}</mdmark-param>`,
  "```",
  "<!-- /html -->",
  "",
  "### 後ろの見出し",
  "",
].join("\n");

/** mdmark が描き、見せ方を適用し終わった要素を待って返却する */
const rendered = async ({ canvas, selector }: { canvas: HTMLElement; selector: string }): Promise<HTMLElement> =>
  waitFor(() => {
    const element = canvas.querySelector<HTMLElement>(selector);
    if (element === null) throw new Error(`${selector} がまだありません`);
    return element;
  });

const meta = {
  title: "Shared/MarkdownBody",
  component: MarkdownBody,
  render: (props: Args) => (
    <div className={classes.wide}>
      <MarkdownBody {...props} />
    </div>
  ),
  args: { source: tableSource(6), display: BODY_VIEW_DEFAULT, fold: true },
} satisfies Meta<Args>;

export default meta;

type Story = StoryObj<Args>;

/** 8 列の表。mdmark の表の機能で描かれ、列の幅と折り返し・並べ替え・ピン止め・列の幅の変更のボタンは mdmark のまま。表が本文の幅からはみ出し、表の中だけが横にスクロールする。描いた直後はどの列も左端に留まらない。画面の CSS が適用した列の幅・フェード・しま模様は無い */
export const MdmarkTable: Story = {};

/** 「ID」と「名前」のピン止めのボタンを押して右へスクロールした。ID と名前の 2 列が左端に留まり、その間の状態の列は留まらない */
export const PinnedColumns: Story = {
  play: async ({ canvasElement }) => {
    (await rendered({ canvas: canvasElement, selector: 'button.mdmark-pin[aria-label="「ID」の列をピン止め"]' })).click();
    (await rendered({ canvas: canvasElement, selector: 'button.mdmark-pin[aria-label="「名前」の列をピン止め"]' })).click();
    const scroll = canvasElement.querySelector<HTMLElement>(".mdmark-table-scroll");
    if (scroll !== null) scroll.scrollLeft = scroll.scrollWidth;
  },
};

/** 本文の背景は周りの面になじむ透明で、ピン止めのボタンで留めた列・表の左右の端の影を隠す覆い・ツールチップは周りの面の色（`--mdmark-color-bg-opaque`）で塗られる。横にスクロールできない側の端に影が出ない */
export const OpaqueBackground: Story = {
  play: async ({ canvasElement }) => {
    (await rendered({ canvas: canvasElement, selector: 'button.mdmark-pin[aria-label="「ID」の列をピン止め"]' })).click();
    const scroll = await rendered({ canvas: canvasElement, selector: ".mdmark-table-scroll" });
    scroll.scrollLeft = Math.floor((scroll.scrollWidth - scroll.clientWidth) / 2);
  },
};

/** 本文で使用している上位 2 つの階層の見出しの頭に開閉の矢印を配置し、開いた状態で描く。中身の無い見出しには配置しない。見出しの文言は選べる */
export const Sections: Story = { args: { source: SECTIONS_SOURCE } };

/** 「料金」の矢印を押して畳んだ。次の同じか上の階層の見出しまでを隠し、下の階層の見出しも一緒に隠す。矢印は `aria-expanded="false"` */
export const Folded: Story = {
  args: { source: SECTIONS_SOURCE },
  play: async ({ canvasElement }) => {
    (await rendered({ canvas: canvasElement, selector: 'button.md-fold[aria-label="料金を開閉"]' })).click();
  },
};

/** 表示の設定でセクションの折りたたみをオフにした。見出しに開閉を配置しない */
export const FoldOff: Story = { args: { source: SECTIONS_SOURCE, display: { ...BODY_VIEW_DEFAULT, fold: false } } };

/** 言語を書き込んだコードブロックは mdmark のコードブロックのバー（言語の札・コピー）と行の部品と色分けで描き、画面の言語の札とコピーのボタンを重ねない。長い行は折り返さず、コードブロックの中だけで横にスクロールできる。言語の札とコピーのボタンは横にスクロールしても同じ位置に残る */
export const CodeBlock: Story = { args: { source: CODE_SOURCE } };

/** mdmark のコピーのボタンを押した直後。ボタンの見た目は mdmark のままで、クリップボードには札とボタンを含まないコードだけが入る */
export const CodeCopied: Story = {
  args: { source: CODE_SOURCE },
  play: async ({ canvasElement }) => {
    const button = await rendered({ canvas: canvasElement, selector: "button.mdmark-code-copy" });
    // ストーリーの画面ではクリップボードの許可に左右されないよう、書き込みを受けるだけの代わりを配置する
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: () => Promise.resolve() } });
    // 元のコピーのマーカーへ戻す待ちを止め、押した直後の状態のまま残す
    const setTimer = window.setTimeout.bind(window);
    window.setTimeout = (() => 0) as unknown as typeof window.setTimeout;
    button.click();
    await new Promise((resolve) => requestAnimationFrame(resolve));
    window.setTimeout = setTimer;
    button.focus({ focusVisible: true });
  },
};

/** 言語 markdown のコードブロック。mdmark が描いた結果で出し、バーの「Raw」を押すと元の Markdown のコードに切り替わる */
export const CodeMarkdownRaw: Story = {
  args: { source: ["```markdown", "## 見出し", "", "- 項目 1", "- 項目 2", "```"].join("\n") },
  play: async ({ canvasElement }) => {
    const raw = await rendered({ canvas: canvasElement, selector: "button.mdmark-code-raw" });
    raw.click();
  },
};

/** 言語 python の 2 階層の字下げを持つコードブロック。字下げの縦線と行の開閉のボタンがあり、キーワードが色分けされる */
export const CodeIndentGuides: Story = {
  args: { source: ["```python", "def total(items):", "    result = 0", "    for item in items:", "        if item > 0:", "            result += item", "    return result", "```"].join("\n") },
};

/** 見出しの下に段落・表・map の図・リストと小見出しを並べた本文。見出しごとに包む要素（md-section-body）の直下のブロック同士に、mdmark の本文と同じ間（--mdmark-space）が空き、小見出しの上の間は mdmark の見出しの間のまま */
export const SectionSpacing: Story = {
  args: {
    source: [
      "## 候補",
      "",
      "候補の説明です。",
      "",
      "| 案 | 内容 |",
      "| --- | --- |",
      "| A | 先に試す |",
      "",
      "<!-- map -->",
      "",
      "```mermaid",
      "flowchart LR",
      "  a --> b",
      "```",
      "",
      "<!-- /map -->",
      "",
      "- 項目 1",
      "- 項目 2",
      "",
      "まとめの段落です。",
      "",
      "### 料金",
      "",
      "料金の説明です。",
    ].join("\n"),
  },
};

/** 本文に外部の URL へのリンクと、同じオリジン・# で始まるリンクを持つ。外部の URL へのリンクだけが target="_blank" と rel="noopener noreferrer" を持つ */
export const ExternalLink: Story = {
  args: { source: ["[外部のページ](https://example.com/)", "", "[同じオリジン](/w/sample/)", "", "[D-1](#id=D-1)"].join("\n") },
};

/** `> [!NOTE]`・`[!TIP]`・`[!IMPORTANT]`・`[!WARNING]`・`[!CAUTION]` の引用を、種類の色の薄い面と細い枠で囲み、見出しにアイコンと「補足」「ヒント」「重要」「警告」「注意」を出す。マーカーの無い引用は今の見た目のまま */
export const Callouts: Story = { args: { source: CALLOUT_SOURCE } };

/** 画面の幅 320px。表は mdmark の表のまま表の中だけで横にスクロールし、本文の区画は横にスクロールしない */
export const Narrow: Story = {
  args: { source: tableSource(6) },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 320px", styles: { width: "320px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 切れ目の無い長い URL とインラインコードを持つ本文 */
const LONG_UNBROKEN_SOURCE = [
  `参照先は https://example.com/${"long-path-segment-".repeat(12)}end です。`,
  "",
  `設定のキーは \`${"veryLongConfigurationKeyName".repeat(8)}\` です。`,
  "",
].join("\n");

/** 画面の幅 320px。切れ目の無い長い URL とインラインコードを本文の幅で折り返して全文を出し、本文の区画を横にスクロールさせない */
export const LongUnbrokenText: Story = {
  args: { source: LONG_UNBROKEN_SOURCE },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 320px", styles: { width: "320px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 音声を埋め込んだ本文（`files/sample.wav` は Storybook の静的なファイル） */
const AUDIO_SOURCE = ["セリフの音声を確かめる。", "", "![セリフの音声](../files/sample.wav)", "", "音声の後ろの段落。", ""].join("\n");

/** 本文に埋め込んだ音声。mdmark が描いた再生バーを、入れ物の高さ・`overflow`・`line-height` で上下を切らずに全体を表示する */
export const AudioEmbed: Story = { args: { source: AUDIO_SOURCE } };

/** 幅 390px で埋め込んだ音声。再生バーを本文の幅に収め、上下を切らず、本文の区画を横にスクロールさせない */
export const AudioEmbedNarrow: Story = {
  args: { source: AUDIO_SOURCE },
  parameters: {
    viewport: {
      options: { narrow390: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow390", isRotated: false } },
};

/** スレッドの書き込みの本文。コードブロックの言語の札とコピーのボタン、Alert の見出しのアイコンを適用し、表は mdmark の表の機能をオフにした共通のスタイルのまま描き、セクションの開閉は適用しない */
export const InThreadPost: Story = {
  args: { source: [CODE_SOURCE, CALLOUT_SOURCE, tableSource(3)].join("\n"), fold: false, tables: false },
};

/** 本文に `<!-- html -->` の範囲（`.mdmark-html`）があり、中に表・見出し・チャート・スライダーを持つ。範囲の中の見出しには開閉を適用せず、範囲の中の表・見出しは書き込んだ HTML と mdmark の部品の見た目のまま描く。範囲の前後の見出しには今までどおり開閉を適用する */
export const EmbeddedHtml: Story = { args: { source: EMBEDDED_SOURCE } };

/** 本文の差分の中の表。追加した行・削除した行を持ち、mdmark の表で描かれる。追加した行・削除した行の面の色と削除した行の取り消し線は、ピン止めのボタンで左端に留めた列のセルにも付き、開閉を配置しない */
export const TableInDiff: Story = {
  args: { source: `${SECTIONS_SOURCE}\n${tableSource(6)}`, fold: false },
  play: async ({ canvasElement }) => {
    (await rendered({ canvas: canvasElement, selector: 'button.mdmark-pin[aria-label="「ID」の列をピン止め"]' })).click();
    const rows = canvasElement.querySelectorAll("tbody tr");
    rows[1]?.classList.add("df-row", "df-add");
    rows[2]?.classList.add("df-row", "df-del");
  },
};

/** 選んだ時点の本文（段落 3 つと箇条書き） */
const DIFF_BEFORE = [
  "# 保存先の決め方",
  "",
  "記録はワークスペースのフォルダに配置する。",
  "",
  "保存先は話し合いを始めるときに一度だけ決め、途中では変えない。",
  "",
  "保存した記録は、保持する回数を超えたものから削除する。",
  "",
  "- 記録の YAML",
  "- 本文の Markdown",
  "",
].join("\n");

/** 今の本文（1 つ目の段落の単語を書き換え、3 つ目の段落を削除し、箇条書きに 1 行追加した） */
const DIFF_AFTER = [
  "# 保存先の決め方",
  "",
  "記録はワークスペースのフォルダにまとめて配置する。",
  "",
  "保存先は話し合いを始めるときに一度だけ決め、途中では変えない。",
  "",
  "- 記録の YAML",
  "- 本文の Markdown",
  "- 添付したファイル",
  "",
].join("\n");

/** 差分の表示で「描いた結果」。書き換えた段落と追加した箇条書きの項目は追加の色と左の余白の `+`、削除した段落は削除の色と `−` で変更前の位置に出る。書き換えた段落の前の文と変わった単語は出さない */
export const DiffRendered: Story = { args: { source: DIFF_AFTER, base: DIFF_BEFORE, fold: false } };

/** 差分の表示で「原文の差分」。mdmark の「変更表示」を押した状態で、前と後のリビジョンの欄に「選んだ時点」「今」が入り、書き換えた行の変わった単語だけが濃い色になる */
export const DiffSource: Story = { args: { source: DIFF_AFTER, base: DIFF_BEFORE, diffView: "source", fold: false } };

/** 差分の表示で、選んだ時点から変わっていない本文。色を付けずに今の本文だけを出す */
export const DiffUnchanged: Story = { args: { source: DIFF_AFTER, base: DIFF_AFTER, fold: false } };

/** 列が多く画面の幅を超える表を、最も狭めたパネルの幅（320px）の本文の区画で描く。表は表の部品の中だけで横にスクロールし、本文の区画は横にスクロールせず、区画の幅を超えて描かれない */
export const WideTableInNarrowPane: Story = {
  args: { source: tableSource(12) },
  render: (props: Args) => (
    <div data-part="narrow-pane" className={classes.narrowPane}>
      <MarkdownBody {...props} />
    </div>
  ),
};

/** ファイルの配置先に無い動画を埋め込んだ本文。動画の場所に「ファイルが見つかりません。」と本文のパスの警告を出し、ほかの段落は描く */
export const EmbedMissing: Story = {
  args: { source: ["打ち合わせの録画を確かめる。", "", "![打ち合わせの録画](../files/missing.mp4)", "", "録画の後ろの段落。", ""].join("\n") },
};

/** ファイルはあるが再生・表示できない動画と画像。それぞれの場所に、再生・表示できない形式であることと本文のパスの警告を出す */
export const EmbedUnsupported: Story = {
  args: { source: ["形式を確かめる。", "", "![壊れた動画](../files/broken.mp4)", "", "![壊れた画像](../files/broken.png)", "", "後ろの段落。", ""].join("\n") },
};

/** 長いパスの無いファイル。本文のパスを警告の中で折り返し、本文の区画を横にスクロールさせない（幅 390px） */
export const EmbedMissingLongPath: Story = {
  args: { source: ["![長い名前の録画](../files/meetings/2026-11-28-weekly-review-of-the-preview-screen-and-the-server-with-a-very-long-file-name-0123456789abcdef.mp4)", ""].join("\n") },
  parameters: {
    viewport: {
      options: { narrow390: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow390", isRotated: false } },
};

/** 読み込めないファイルが多い。ファイルごとに警告を出す */
export const EmbedMissingMany: Story = {
  args: { source: Array.from({ length: 8 }, (_, index) => `![録画 ${String(index + 1)}](../files/missing-${String(index + 1)}.mp4)\n`).join("\n") },
};

/** 右側の目次をオンにした本文。本文の右上に mdmark の目次のボタンを出し、押すと h1〜h3 の見出しを入れ子にした目次を開き、項目を押すとその見出しへ移る */
export const SideToc: Story = {
  args: { source: ["# 目的", "", "本文", "", "## 保存先", "", "本文", "", "### 決め方", "", "本文", ""].join("\n"), sideToc: true },
};

/** 本文に動画と音声を埋め込み、表のセルにも動画を持つ本文（`files/sample.webm`・`files/sample.wav` は Storybook の静的なファイル） */
const MEDIA_SOURCE = [
  "打ち合わせの録画と音声を確かめる。",
  "",
  "![打ち合わせの録画](../files/sample.webm)",
  "",
  "![セリフの音声](../files/sample.wav)",
  "",
  "| 項目 | 録画 |",
  "| --- | --- |",
  "| 打ち合わせ | ![打ち合わせの録画](../files/sample.webm) |",
  "",
].join("\n");

/** 録音中のマーカーの読み上げの名前 */
const BLOCKED_LABEL = "録音中のため再生できません";

/** 録音中の動画と音声。再生バーを削除し、動画の下端と音声の位置に録音中のマーカーと再生位置のスライダーを配置する。スライダーは再生せずに再生位置だけを動かし、マーカーを押すと `onBlockedPlay` を呼ぶ。表のセルの再生のボタンは今と同じく再生のダイアログを開き、ダイアログの中の動画も同じバーにする */
export const MediaBlocked: Story = {
  args: { source: MEDIA_SOURCE, mediaBlocked: true, onBlockedPlay: fn() },
  play: async ({ args, canvasElement }) => {
    const mark = await rendered({ canvas: canvasElement, selector: `button[aria-label="${BLOCKED_LABEL}"]` });
    await userEvent.click(mark);
    await expect(args.onBlockedPlay).toHaveBeenCalledTimes(1);
    const video = canvasElement.querySelector("video");
    await expect(video?.hasAttribute("controls")).toBe(false);
    await expect(canvasElement.querySelector('input[type="range"][aria-label="再生位置"]')).not.toBeNull();
    await expect(video?.paused).toBe(true);
  },
};

/** 幅 390px で録音中の動画と音声。録音中のマーカーとスライダーのバーは本文の区画を横にスクロールさせない */
export const MediaBlockedNarrow: Story = {
  args: { source: MEDIA_SOURCE, mediaBlocked: true, onBlockedPlay: fn() },
  parameters: {
    viewport: {
      options: { narrow390: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow390", isRotated: false } },
};

/** 取り込み先のパス → 本文（`includes.load` が返却する） */
const INCLUDE_TEXTS: Record<string, string> = {
  "files/prompt.txt": "あなたは話し合いの記録係です。\n決めたことを短く書き留めます。\n迷ったら利用者に確かめます。\n",
  "docs/parts/overview.mark.md": ["## 部品の概要", "", "部品の Markdown の本文です。", "", '<!-- include: {"path": "../../files/prompt.txt", "lines": {"from": 2, "to": 2}} -->', ""].join("\n"),
  "docs/A-2.mark.md": ["# ほかの資料", "", "## 決め方", "", "ほかの資料の見出し「決め方」の中身です。", "", "## 対象外", "", "取り込まない段落です。", ""].join("\n"),
};

/** 取り込みのマーカーを 3 つ持つ本文 */
const INCLUDES_SOURCE = [
  "# 取り込みの見本",
  "",
  "テキストのファイルの全体:",
  "",
  '<!-- include: {"path": "../files/prompt.txt"} -->',
  "",
  "項目でない Markdown:",
  "",
  '<!-- include: {"path": "parts/overview.mark.md"} -->',
  "",
  "ほかの資料の見出しの中:",
  "",
  '<!-- include: {"path": "A-2.mark.md", "heading": "決め方"} -->',
  "",
].join("\n");

/** 取り込み先の取得に使用する QueryClient の入れ物 */
const withQueryClient = (props: Args) => (
  <QueryClientProvider client={new QueryClient()}>
    <MarkdownBody {...props} />
  </QueryClientProvider>
);

/** 取り込みのマーカーの場所に取り込み先の本文を描く。取り込んだ Markdown の中のマーカーも描き、記載の警告を出さない */
export const Includes: Story = {
  args: { source: INCLUDES_SOURCE, includes: { docPath: "docs/A-1.mark.md", load: (path: string) => Promise.resolve(INCLUDE_TEXTS[path] ?? null) } },
  render: withQueryClient,
};

/** 取得できない取り込み先とワークスペースの外部を指す取り込み先。どちらの場所にも記載の警告を出し、ほかの段落は描く */
export const IncludeUnavailable: Story = {
  args: {
    source: ["前の段落。", "", '<!-- include: {"path": "../files/missing.txt"} -->', "", '<!-- include: {"path": "../../outside.txt"} -->', "", "後ろの段落。", ""].join("\n"),
    includes: { docPath: "docs/A-1.mark.md", load: fn(() => Promise.resolve(null)) },
  },
  render: withQueryClient,
};

/** ファイルツリーと mermaid の図。ツリーは mdmark のファイルツリーのまま描き、図は SVG で描く */
export const FileTree: Story = {
  args: { source: ["```tree", "docs/", "├── A-1.mark.md", "└── parts/", "    └── overview.mark.md", "```", "", "```mermaid", "flowchart LR", "  A --> B", "```", ""].join("\n") },
  play: async ({ canvasElement }) => {
    // 詳細パネルと同じく、mermaid を読み込んでから、描いた後に図を描く
    await loadLibrary("mermaid");
    await waitFor(() => expect(canvasElement.querySelector(".mdmark-tree")).not.toBeNull());
    await renderDiagrams(canvasElement);
  },
};

/** `open: false` を指定した `section` マーカー */
const CLOSED_MARKER = '<!-- section: {"open": false} -->';

/** 差分の表示の「描いた結果」で、見出しを畳める。変更を含む「目的」は閉じる指定でも開き、変更の無い「決め方」は指定のとおり閉じて描く */
export const DiffRenderedFolded: Story = {
  args: {
    source: ["## 目的", CLOSED_MARKER, "", "話し合いの記録を短くまとめる。", "", "## 保存先", "", "ワークスペースのフォルダ。", "", "## 決め方", CLOSED_MARKER, "", "利用者が選ぶ。", ""].join("\n"),
    base: ["## 目的", CLOSED_MARKER, "", "話し合いの記録を残す。", "", "## 保存先", "", "ワークスペースのフォルダ。", "", "## 決め方", CLOSED_MARKER, "", "利用者が選ぶ。", ""].join("\n"),
    fold: true,
  },
};

/** 2 階層目の「作成の記録」と 4 階層目の「補足」が閉じる指定を持ち、コードブロックの中にマーカーの記載例を持つ本文 */
const CLOSED_SOURCE = [
  "## 概要",
  "",
  "概要の段落です。",
  "",
  "```",
  CLOSED_MARKER,
  "```",
  "",
  "## 作成の記録",
  CLOSED_MARKER,
  "",
  "作成の記録の段落です。",
  "",
  "### 台本",
  "",
  "台本の段落です。",
  "",
  "#### 補足",
  CLOSED_MARKER,
  "",
  "補足の段落です。",
  "",
  "#### 参考",
  "",
  "参考の段落です。",
  "",
].join("\n");

/** 閉じる指定の見出しを、上位 2 つの階層でも 3 階層目でも閉じて描き、3 階層目の「補足」にも開閉の矢印を配置する。指定の無い見出しは開き、3 階層目の「参考」には矢印を配置しない。コードブロックの中のマーカーは適用しない */
export const SectionClosedByDefault: Story = { args: { source: CLOSED_SOURCE } };

/** 閉じる指定を持つ本文で、セクションの折りたたみをオフにした。開閉の矢印を配置せず、全て開く */
export const SectionClosedFoldOff: Story = { args: { source: CLOSED_SOURCE, display: { ...BODY_VIEW_DEFAULT, fold: false } } };

/** 閉じる指定の見出し・表・組の名前を持たないタブ・`details` マーカーの範囲を持つ本文 */
const STATEFUL_SOURCE = [
  "## 一覧",
  "",
  "| 名前 | 件数 |",
  "| --- | --- |",
  "| い | 2 |",
  "| あ | 3 |",
  "| う | 1 |",
  "",
  "<!-- tabs -->",
  "",
  "### 手順",
  "",
  "手順の段落です。",
  "",
  "### 例",
  "",
  "例の段落です。",
  "",
  "<!-- /tabs -->",
  "",
  '<!-- details: {"title": "内訳"} -->',
  "",
  "内訳の段落です。",
  "",
  "<!-- /details -->",
  "",
  "## 記録",
  CLOSED_MARKER,
  "",
  "記録の段落です。",
  "",
].join("\n");

/** 状態を変えた後に「開き直す」を押すと、部品をアンマウントして同じ引数で再マウントする */
const Remountable = (props: Args) => {
  const [mounted, setMounted] = useState(true);
  return (
    <div className={classes.wide}>
      <button type="button" data-part="remount" onClick={() => { setMounted((current) => !current); }}>
        {mounted ? "閉じる" : "開き直す"}
      </button>
      {mounted ? <MarkdownBody {...props} /> : null}
    </div>
  );
};

/** 表を並べ替え、2 つ目のタブを選び、`details` と「記録」を開いてから、同じ `stateKey` で再マウントした。変えた状態のまま描く */
export const StateRestored: Story = {
  args: { source: STATEFUL_SOURCE, stateKey: "A-1" },
  render: (props: Args) => <Remountable {...props} />,
  // 前に開いたストーリーで保存した状態を、描く前に削除する
  beforeEach: () => {
    sessionStorage.clear();
  },
  play: async ({ canvasElement }) => {
    await userEvent.click(await rendered({ canvas: canvasElement, selector: 'button.md-fold[aria-label="記録を開閉"]' }));
    await userEvent.click(await rendered({ canvas: canvasElement, selector: "details.mdmark-collapsible > summary" }));
    const tabs = canvasElement.querySelectorAll<HTMLElement>('[role="tab"]');
    if (tabs[1] !== undefined) await userEvent.click(tabs[1]);
    await userEvent.click(await rendered({ canvas: canvasElement, selector: "button.mdmark-sort" }));
    const remount = await rendered({ canvas: canvasElement, selector: "[data-part='remount']" });
    await userEvent.click(remount);
    await userEvent.click(remount);
    await expect(await rendered({ canvas: canvasElement, selector: 'button.md-fold[aria-label="記録を開閉"]' })).toHaveAttribute("aria-expanded", "true");
    await expect(await rendered({ canvas: canvasElement, selector: "details.mdmark-collapsible" })).toHaveAttribute("open");
  },
};

/** 縦長の画像と動画（`files/tall.svg`・`files/tall.webm` は Storybook の静的なファイル）。設定が無いため、高さが画面の高さの 40% に収まり、縦横の比を保つ */
export const MediaMaxHeight: Story = {
  args: { source: ["![縦長の画像](../files/tall.svg)", "", "![縦長の動画](../files/tall.webm)", ""].join("\n") },
};

/** 先頭の `page` マーカーで高さの上限を 20% にした本文の縦長の画像 2 つ。指定の無い画像は 20%、`{max-height=10%}` を持つ画像は 10% に収まる */
export const MediaMaxHeightByPage: Story = {
  args: { source: ['<!-- page: {"media": {"max-height": "20%"}} -->', "", "![資料の上限の画像](../files/tall.svg)", "", "![画像ごとの上限の画像](../files/tall.svg){max-height=10%}", ""].join("\n") },
};

/** 本文のスクロール領域より長い本文（見出し 12 個） */
const LONG_SOURCE = Array.from({ length: 12 }, (_, index) => `## 見出し ${String(index + 1)}\n\n${"本文の段落です。".repeat(30)}\n`).join("\n");

/** 右側の目次をオンにした長い本文を、下端にボタンを持つ入れ物の中で中ほどまでスクロールした。目次は本文の列の中にあり、下端のボタンと重ならない */
export const SideTocLongBody: Story = {
  args: { source: LONG_SOURCE, sideToc: true },
  render: (props: Args) => (
    <div className={`${classes.box} ${classes.column}`}>
      <div data-part="scroll" className={classes.scroll}>
        <MarkdownBody {...props} />
      </div>
      <button type="button" data-part="bottom-button" className={classes.bottomButton}>
        下端のボタン
      </button>
    </div>
  ),
  play: async ({ canvasElement }) => {
    const scroll = canvasElement.querySelector<HTMLElement>("[data-part='scroll']");
    await waitFor(() => expect(canvasElement.querySelector("h2")).not.toBeNull());
    scroll?.scrollTo({ top: (scroll.scrollHeight - scroll.clientHeight) / 2 });
    const button = canvasElement.querySelector<HTMLElement>("[data-part='bottom-button']");
    if (button !== null) await userEvent.click(button);
  },
};

/** `showLoading` を指定して mdmark を待っている。本文の代わりに読み込み中の表示を出し、原文と読み込めない旨は出さない */
export const LibraryLoading: Story = { args: { source: LONG_SOURCE, showLoading: true }, beforeEach: () => stallLibrary({ name: "mdmark", elapsed: 2000 }) };
