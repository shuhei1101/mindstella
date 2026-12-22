// 詳細パネルの画面のストーリー。検討事項の案のカード（記号のアイコン・推奨と採用のバッジ・一覧の下の推奨の理由）と、本文と補足の欄の見分け方・本文の目次・外部の資料を描く
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { useState, type ComponentProps, type ReactNode } from "react";
import { waitFor } from "storybook/test";

import { DetailFullscreen } from "@/features/detail/detail-fullscreen/detail-fullscreen";
import { DetailPanel } from "@/features/detail/detail-panel/detail-panel";
import { BodyLoading } from "@/shared/components/body-loading";
import { buildIndex, type ExternalDocState, type MindmapData } from "@/shared/core/records";
import { BodyLoadingSlot } from "@/testing/body-loading-slot";
import { RECORDS } from "@/testing/msw/handlers";
import { worker } from "@/testing/msw/browser";
import { failLibrary, stallLibrary } from "@/testing/stalled-libraries";
import { InStoryRouter } from "@/testing/story-router";

import classes from "./detail-panel-screen.stories.module.css";

const DECISIONS = [
  {
    id: "D-7",
    title: "計算式の参照の書き方",
    status: "未決定",
    lead: "表の計算式で、ほかの表の値を**どう指すか**を決める。",
    options: [
      { key: "A", content: "セルの番地で指す", pros: "書き方が短い", cons: "行を足すと参照が壊れる" },
      { key: "B", content: "列の名前で指す", pros: "行を足しても参照が壊れない", cons: "名前を付ける手間がかかる", recommended: true, reason: "参照は壊れず、計算式は読める名前で記載できるため" },
    ],
  },
  {
    id: "D-8",
    title: "記録の保存先",
    status: "決定済み",
    answer: "ワークスペースの直下に置く",
    options: [
      { key: "A", content: "ワークスペースの直下", adopted: true, reason: "記録とコードを同じリポジトリで扱える" },
      { key: "B", content: "ホームの設定フォルダ", adopted: false, reason: "端末を移ると記録を持ち出せない" },
    ],
  },
];

/** 案の数の場面（多い・上限を超える）の案 */
const optionsOf = (count: number) => Array.from({ length: count }, (_, at) => ({ key: String.fromCharCode(65 + (at % 26)) + (at >= 26 ? String(Math.floor(at / 26)) : ""), content: `案 ${String(at + 1)} の中身` }));

/** データの量の場面の検討事項（長い・多い・上限を超える・空） */
const VOLUME_DECISIONS = [
  {
    id: "D-20",
    title: "話し合いの記録を端末の外へ持ち出すときの保存先と、持ち出した記録を別の端末で読み込み直すときの手順の決め方（https://example.com/very/long/path/without/any/breaks/in/it を含む）",
    status: "未決定",
    options: [
      { key: "A", content: "ワークスペースの直下の記録のフォルダをそのまま別の端末へ写し、写した先でサーバーが読み込み直すときに移し替えを当てる。写す途中で書き換えた記録は、写した後の点検で見つける", pros: "手順が短い", cons: "写す途中の書き換えを取りこぼす" },
      { key: "B", content: "書き出しの 1 枚の HTML にして渡す", recommended: true, reason: "記録を書き換えずに読める" },
    ],
  },
  { id: "D-21", title: "案の多い検討事項", status: "未決定", options: optionsOf(8) },
  { id: "D-22", title: "案が上限を超える検討事項", status: "未決定", options: optionsOf(30) },
  { id: "D-23", title: "", status: "未決定", options: [] },
  { id: "D-24", title: "関係する項目のタイトルが長い検討事項", status: "未決定", options: [], related: [{ to: "D-20", type: "depends_on" }, { to: "D-23", type: "see_also" }] },
];

/** 本文に見出しを持ち、関連・リンク・参照元を持つ資料 */
const DOCS = [
  {
    id: "A-9",
    title: "記録の保存先の調べ",
    status: "完成",
    description: "記録をどこに置くかを比べた資料",
    body: "docs/A-9.mark.md",
    related: [{ to: "D-8", type: "see_also" }],
    links: [{ title: "保存先の比較の表", url: "https://example.com/storage" }],
  },
  { id: "A-10", title: "セリフの音声", status: "完成", body: "docs/A-10.mark.md" },
  { id: "A-11", title: "話し合いの進め方の手引き", status: "完成", body: "docs/A-11.mark.md" },
  { id: "A-12", title: "台本 1", status: "下書き", external: { source: "ext", ref: "develop", path: "content/scripts/s1.mark.md" } },
  { id: "A-13", title: "台本 2", status: "下書き", external: { source: "ext", ref: "feature", path: "content/scripts/s2.mark.md" } },
  { id: "A-14", title: "台本 3", status: "下書き", external: { source: "ext", ref: "develop", path: "content/scripts/s3.mark.md" } },
  { id: "A-15", title: "台本 4", status: "下書き", external: { source: "ext", ref: "develop", path: "content/scripts/s4.mark.md" } },
  { id: "A-17", title: "プロンプト 1", status: "下書き", external: { source: "ext", ref: "develop", path: "content/prompts/p1.yaml" } },
  { id: "A-18", title: "プロンプト 2", status: "下書き", external: { source: "ext", ref: "develop", path: "content/prompts/opening-greeting-and-comment-pickup-for-the-long-stream.yaml" } },
  { id: "A-19", title: "プロンプト 3", status: "下書き", external: { source: "ext", ref: "develop", path: "content/prompts/p3.yaml" } },
  {
    id: "A-16",
    title: "配信の冒頭のあいさつと、視聴者からのコメントを拾って話題を広げる流れを決めた台本の長いタイトルの資料",
    status: "下書き",
    external: {
      source: "aituber-characters-and-scripts",
      ref: "feature/script-writing-rules-for-long-stream",
      path: "content/scripts/2026/12/opening-greeting-and-comment-pickup-for-the-long-stream-on-weekend.mark.md",
    },
  },
];

const NOTES = [{ id: "N-1", title: "保存先のメモ", status: "未整理", content: "A-9 を読み返す", related: [{ to: "A-9", type: "see_also" }] }];

const BODY_A9 = ["# 目的", "", "記録の保存先を決める。", "", "## 保存先", "", "ワークスペースの直下とホームの設定フォルダを比べる。", "", "### 決め方", "", "記録とコードを同じリポジトリで扱えるかで決める。", "", "## 残る論点", "", "端末を移ったときの持ち出し。"].join("\n");

/** 外部の資料の本文（配信元 ext のブランチ develop・feature の文書） */
const BODY_EXTERNAL_DEVELOP = ["# develop の台本", "", "冒頭のあいさつは長い。", "", "| 場面 | 話す人 |", "| --- | --- |", "| 冒頭 | 司会 |", "| 本題 | ゲスト |"].join("\n");
const BODY_EXTERNAL_FEATURE = ["# feature の台本", "", "締めのあいさつを決める。"].join("\n");

/** 変換のスクリプトの長い標準エラー（スタックトレースと長いパス） */
const LONG_CONVERSION_ERROR = [
  "/home/user/projects/aituber-characters-and-scripts/scripts/converters/convert_prompt_to_markdown_with_parts_and_variables.py が終了コード 1 で終わりました",
  "Traceback (most recent call last):",
  '  File "/home/user/projects/aituber-characters-and-scripts/scripts/converters/convert_prompt_to_markdown_with_parts_and_variables.py", line 128, in <module>',
  "    main()",
  '  File "/home/user/projects/aituber-characters-and-scripts/scripts/converters/convert_prompt_to_markdown_with_parts_and_variables.py", line 97, in render_parts',
  "    for part in document['parts']:",
  "KeyError: 'parts'",
  ...Array.from({ length: 12 }, (_, index) => `  変換の対象: content/prompts/opening-greeting-and-comment-pickup-for-the-long-stream.yaml の parts[${String(index)}]`),
].join("\n");

/** 記録の取得が返却する外部の資料の状態（資料の ID → 状態） */
const externalOk = (body: string): ExternalDocState => ({ status: "ok", missing: null, body, marked_body: null, body_format: "markdown", conversion_error: null });
const EXTERNAL_DOCS: Record<string, ExternalDocState> = {
  "A-12": externalOk(BODY_EXTERNAL_DEVELOP),
  "A-13": externalOk(BODY_EXTERNAL_FEATURE),
  "A-14": { status: "missing", missing: "doc", body: null, marked_body: null, body_format: null, conversion_error: null },
  "A-15": { status: "unreachable", missing: null, body: null, marked_body: null, body_format: null, conversion_error: null },
  "A-17": { status: "no_body", missing: null, body: null, marked_body: null, body_format: null, conversion_error: "scripts/convert_prompt.py が終了コード 1 で終わりました: KeyError: 'parts'" },
  "A-18": { status: "no_body", missing: null, body: null, marked_body: null, body_format: null, conversion_error: LONG_CONVERSION_ERROR },
  "A-19": { status: "no_body", missing: null, body: null, marked_body: null, body_format: null, conversion_error: null },
  "A-16": externalOk(BODY_EXTERNAL_DEVELOP),
};

/** 外部の資料を AI が直コミットできない理由（資料の ID → 理由。無い資料は修正できる） */
const UNCOMMITTABLE: Record<string, string> = {
  "A-13": "ブランチ feature は、配信元の設定で直コミットを許可していません。",
  "A-16": "ブランチ feature/script-writing-rules-for-long-stream は、配信元 aituber-characters-and-scripts の設定で直コミットを許可していないうえ、作業フォルダもありません。",
};

/** 音声を埋め込んだ本文（`files/sample.wav` は Storybook の静的なファイル） */
const BODY_A10 = ["セリフの音声を確かめる。", "", "![セリフの音声](../files/sample.wav)", "", "音声の後ろの段落。"].join("\n");

/** 詳細パネルの高さの数倍の長さの本文（下までスクロールすると本文の中のタブが隠れる） */
const BODY_A11 = Array.from({ length: 12 }, (_, step) => [`## 手順 ${String(step + 1)}`, "", "話し合いの記録を読み返し、決めたことと残る論点を分けて書き出す。決めたことは検討事項の採用した案と理由に、残る論点は未決定の検討事項に記録する。", ""].join("\n")).join("\n");

/** サーバーの記録の取得が項目に入れるファイルの絶対パス（見出しのパスのコピーに使用する） */
const WORKSPACE_ROOT = "/home/user/projects/mindstella-workspace";
const withFilePath = <T extends object,>(items: T[], file: string): T[] => items.map((item) => ({ ...item, file_path: `${WORKSPACE_ROOT}/.mindstella/${"body" in item && typeof item.body === "string" ? item.body : file}` }));

const DATA = { ...RECORDS, decisions: withFilePath([...DECISIONS, ...VOLUME_DECISIONS], "decisions.yaml"), docs: withFilePath(DOCS, "docs.yaml"), notes: withFilePath(NOTES, "notes.yaml"), bodies: { "docs/A-9.mark.md": BODY_A9, "docs/A-10.mark.md": BODY_A10, "docs/A-11.mark.md": BODY_A11 }, external_docs: EXTERNAL_DOCS } as unknown as MindmapData;

/** 見出しの切り替えのボタンで選んだタブを持つ詳細パネル（アプリでは外枠が持つ） */
const TabbedPanel = (props: Omit<ComponentProps<typeof DetailPanel>, "selection" | "onSelectTab">) => {
  const [selection, setSelection] = useState<ComponentProps<typeof DetailPanel>["selection"]>(null);
  return <DetailPanel {...props} selection={selection} onSelectTab={setSelection} />;
};

const respond = () =>
  worker.use(
    http.get("*/api/records", () => HttpResponse.json(DATA)),
    http.get("*/api/external-docs/:id/commit-check", ({ params }) => HttpResponse.json({ uncommittable: UNCOMMITTABLE[String(params["id"])] ?? null })),
  );

const panelOf = (id: string, sibling?: { position: number; total: number }) => {
  const Panel = () => <TabbedPanel id={id} index={buildIndex(DATA)} {...(sibling === undefined ? {} : { sibling: { ...sibling, onPrev: () => undefined, onNext: () => undefined } })} />;
  return Panel;
};

/** 画面の高さに収めた詳細パネル（本文のスクロール領域が縦にスクロールする） */
const fullHeightOf = (id: string) => {
  const Panel = () => (
    <div className={classes.box}>
      <TabbedPanel id={id} index={buildIndex(DATA)} />
    </div>
  );
  return Panel;
};

/** 詳細の全画面（中央のモーダル） */
const fullscreenOf = (id: string) => {
  const Panel = () => {
    const [selection, setSelection] = useState<ComponentProps<typeof DetailFullscreen>["selection"]>(null);
    return <DetailFullscreen id={id} index={buildIndex(DATA)} selection={selection} onSelectTab={setSelection} />;
  };
  return Panel;
};

/** 項目へのまだ送信していない新規スレッドを `count` 件返すレビュー中の書き込み */
const pendingThreads = (target: string, count: number) =>
  worker.use(
    http.get("*/api/comments", () =>
      HttpResponse.json({ items: Array.from({ length: count }, (_, at) => ({ id: `C-${String(at + 1)}`, target, loc: null, thread: null, body: `コメント ${String(at + 1)}`, created: "2026-11-30T00:00:00+00:00" })), drafts: [] }),
    ),
  );

const meta = {
  title: "Features/Detail/DetailPanelScreen",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  beforeEach: respond,
  args: { path: "/?tab=decisions&id=D-7", screen: panelOf("D-7") },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 未決定の検討事項。記号を左上の丸いアイコン、推奨を本文と分けたバッジにし、推奨の案 B のカードの一番下に「推奨理由」の欄を出す */
export const Recommended: Story = {};

/** 決定済みの検討事項。採用・不採用をバッジにし、理由はカードの中に出す */
export const Decided: Story = { args: { path: "/?tab=decisions&id=D-8", screen: panelOf("D-8") } };

/** 本文に見出しを持つ資料。見出しに目次のボタン・種類の文字・本文の形式の札を出さず、本文の右側に mdmark の目次を出す */
export const BodyToc: Story = { args: { path: "/?tab=docs&id=A-9", screen: fullHeightOf("A-9") } };

/** 本文を下までスクロールした後。見出しに本文・関連・コメントのアイコンだけの切り替えを出したまま保つ */
export const HeaderTabsWhenScrolled: Story = {
  args: { path: "/?tab=docs&id=A-11", screen: fullHeightOf("A-11") },
  play: async ({ canvasElement }) => {
    const body = await waitFor(() => {
      const found = canvasElement.querySelector<HTMLElement>(".panel-body");
      if (found === null || found.scrollHeight <= found.clientHeight) throw new Error("本文がまだ描かれていない");
      return found;
    });
    body.scrollTop = body.scrollHeight;
    body.dispatchEvent(new Event("scroll"));
  },
};

/** 見出しのコメントの切り替えのボタンの件数（1 桁）。本文を下までスクロールした後、ボタンの内側の右上に件数を重ねる */
export const HeaderTabsWithComments: Story = {
  ...HeaderTabsWhenScrolled,
  beforeEach: () => {
    respond();
    pendingThreads("A-11", 3);
  },
};

/** 見出しのコメントの切り替えのボタンの件数が上限を超える（120 件）。`99+` と出す */
export const HeaderTabsWithManyComments: Story = {
  ...HeaderTabsWhenScrolled,
  beforeEach: () => {
    respond();
    pendingThreads("A-11", 120);
  },
};

/** 詳細パネルを狭めた見出し。一覧の並びの位置を省き、閉じるボタン以外を横にスクロールさせる */
export const NarrowHeader: Story = {
  args: { path: "/?tab=decisions&id=D-7", screen: panelOf("D-7", { position: 2, total: 3 }) },
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 一覧・表・ボードから開いた検討事項。見出しに、元の画面の今の並びで前後の項目へ移るボタンと位置（2 / 3）を出す */
export const SiblingNav: Story = { args: { path: "/?tab=decisions&id=D-7", screen: panelOf("D-7", { position: 2, total: 3 }) } };

/** 並びの末尾の項目。次の項目へ移るボタンは押せない */
export const SiblingNavLast: Story = { args: { path: "/?tab=decisions&id=D-8", screen: panelOf("D-8", { position: 3, total: 3 }) } };

/** 音声を埋め込んだ資料の本文。再生バーの上下を切らずに全体を表示する */
export const AudioBody: Story = { args: { path: "/?tab=docs&id=A-10", screen: panelOf("A-10") } };

/** 長い（データの量の場面）。タイトルと案の中身が長く、切れ目の無い URL を含む。見出しの ID は折り返さず、案の中身だけを折り返す */
export const LongText: Story = { args: { path: "/?tab=decisions&id=D-20", screen: panelOf("D-20", { position: 20, total: 120 }) } };

/** 多い（データの量の場面）。案が 8 件。どのカードも「選択」のトグルを右上に持つ */
export const Many: Story = { args: { path: "/?tab=decisions&id=D-21", screen: panelOf("D-21") } };

/** 上限を超える（データの量の場面）。案が 30 件。本文のスクロール領域の中で縦にスクロールする */
export const OverLimit: Story = { args: { path: "/?tab=decisions&id=D-22", screen: panelOf("D-22") } };

/** 空（データの量の場面）。タイトルも案も無い検討事項。見出しに項目の ID を出す */
export const Empty: Story = { args: { path: "/?tab=decisions&id=D-23", screen: panelOf("D-23") } };

/** 関係する項目のタイトルが長い。前提の D-20 のタイトルを行の幅で省略し、ポインターを重ねると全文を出す。関連のタイトルが空の D-23 は ID のみを出す */
export const RelatedLongTitle: Story = { args: { path: "/?tab=decisions&id=D-24", screen: panelOf("D-24") } };

/** 一覧で場所を表示するボタンを持つ詳細パネル（一覧から開いた項目と、本文のリンクで開いた項目のどちらでも出す） */
const locatePanelOf = (id: string, sibling?: { position: number; total: number }) => {
  const Panel = () => <TabbedPanel id={id} index={buildIndex(DATA)} {...(sibling === undefined ? {} : { sibling: { ...sibling, onPrev: () => undefined, onNext: () => undefined } })} />;
  return Panel;
};

/** 見出しに「一覧で場所を表示する」のアイコンのボタンを出す。本文のリンクで開いた資料（後ろの画面は検討事項のまま） */
export const Locate: Story = { args: { path: "/?tab=decisions&id=A-9", screen: locatePanelOf("A-9") } };

/** 一覧から開いた検討事項。前後の項目へ移るボタンと並べて「一覧で場所を表示する」を出す */
export const LocateWithSibling: Story = { args: { path: "/?tab=decisions&id=D-7", screen: locatePanelOf("D-7", { position: 2, total: 3 }) } };

/** 狭めた見出し。「一覧で場所を表示する」も横にスクロールする並びに入り、閉じるボタンは右端に留まる */
export const LocateNarrow: Story = {
  args: { path: "/?tab=decisions&id=D-7", screen: locatePanelOf("D-7", { position: 2, total: 3 }) },
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 外部の資料。タイトルの下に「外部」の札・配信元 ext・ブランチ develop・パスを出し、develop の本文を描く。編集のボタンは出さず、お気に入りの星は出す */
export const ExternalDoc: Story = { args: { path: "/?tab=docs&id=A-12", screen: fullHeightOf("A-12") } };

/** AI が直コミットできない外部の資料。配信元の下に、AI が修正できない理由を出す */
export const ExternalDocNotCommittable: Story = { args: { path: "/?tab=docs&id=A-13", screen: panelOf("A-13") } };

/** 外部の文書が見つからない。本文の代わりに、配信元のブランチに文書が無いことを出す */
export const ExternalDocMissing: Story = { args: { path: "/?tab=docs&id=A-14", screen: panelOf("A-14") } };

/** 外部の資料の配信元につながらない。見つからないときと違う文言と、再試行のボタンを出す */
export const ExternalDocUnreachable: Story = { args: { path: "/?tab=docs&id=A-15", screen: panelOf("A-15") } };

/** 外部の資料の本文を配信元で変換できない。見つからないときと違う文言と、変換の失敗の理由を出す。再試行のボタンは出さない */
export const ExternalDocNoBody: Story = { args: { path: "/?tab=docs&id=A-17", screen: panelOf("A-17") } };

/** 本文も変換の結果も持たず、変換の失敗の理由も無い（変換のスクリプトを持たない種類になった文書など）。原因を変換のスクリプトに限らない文言を出す */
export const ExternalDocNoBodyWithoutError: Story = { args: { path: "/?tab=docs&id=A-19", screen: panelOf("A-19") } };

/** 変換の失敗の長い理由（複数行のスタックトレース・長いパス）。切らずに折り返し、決めた高さを超えた分は理由の中でスクロールする */
export const ExternalDocNoBodyLongText: Story = { args: { path: "/?tab=docs&id=A-18", screen: panelOf("A-18") } };

/** 外部の資料の詳細の全画面。全画面にも配信元・ブランチ・パスと develop の本文を出し、編集のボタンは出さない */
export const ExternalDocFullscreen: Story = { args: { path: "/?tab=docs&id=A-12&full=1", screen: fullscreenOf("A-12") } };

/** 外部の資料の長いタイトル・配信元・ブランチ・パスと、長い修正できない理由。配信元・ブランチ・パスと理由は切らずに折り返す */
export const ExternalDocLongText: Story = { args: { path: "/?tab=docs&id=A-16", screen: panelOf("A-16") } };

/** 外部の資料の長い値の全画面。配信元・ブランチ・パスと理由を切らずに折り返す */
export const ExternalDocLongTextFullscreen: Story = { args: { path: "/?tab=docs&id=A-16&full=1", screen: fullscreenOf("A-16") } };

/** 本文の位置に読み込み中の表示を差し込んだ、mdmark を読み込む途中の詳細パネル */
const loadingPanelOf = (id: string, loading: ReactNode) => {
  const Panel = fullHeightOf(id);
  const Loading = () => (
    <BodyLoadingSlot into="[data-body-view]" loading={loading}>
      <Panel />
    </BodyLoadingSlot>
  );
  return Loading;
};

const stalled = () => {
  respond();
  return stallLibrary("mdmark");
};

/** mdmark を待つ間（1 秒を超えたとき）。本文の見出しの下に、回るアイコンと「本文を読み込んでいます」を出す。見出し・タブ・コメントの入力はそのまま使用できる */
export const BodyLibraryLoading: Story = { args: { path: "/?tab=docs&id=A-9", screen: loadingPanelOf("A-9", <BodyLoading />) }, beforeEach: stalled };

/** mdmark を 10 秒以上待っている。同じ位置の文言を「本文の読み込みに時間がかかっています」に替える */
export const BodyLibrarySlow: Story = { args: { path: "/?tab=docs&id=A-9", screen: loadingPanelOf("A-9", <BodyLoading slow />) }, beforeEach: stalled };

/** 文言を出さない案。本文の見出しの下に、回るアイコンのみを出す */
export const BodyLibraryLoadingIconOnly: Story = { args: { path: "/?tab=docs&id=A-9", screen: loadingPanelOf("A-9", <BodyLoading iconOnly />) }, beforeEach: stalled };

/** 待ちの上限を超えたとき。今の読み込みの失敗と同じ通知と、本文の原文を出す */
export const BodyLibraryFailed: Story = {
  args: { path: "/?tab=docs&id=A-9", screen: fullHeightOf("A-9") },
  beforeEach: () => {
    respond();
    return failLibrary("mdmark");
  },
};

/** mermaid の図を持つ資料と、本文の「目的」の段落を書き換えた資料 */
const BODY_DIAGRAM = ["# 目的", "", "記録の流れを決める。", "", "```mermaid", "flowchart LR", "  A[話し合い] --> B[記録]", "  B --> C[資料]", "```", "", "図の後ろの段落。"].join("\n");
const BODY_REWRITTEN = ["# 目的", "", "記録の保存先と、持ち出し方を決める。", "", "## 保存先", "", "ワークスペースの直下に置く。"].join("\n");
const LIBRARY_DATA = {
  ...DATA,
  docs: withFilePath(
    [
      { id: "A-30", title: "記録の流れ", status: "完成", body: "docs/A-30.mark.md" },
      {
        id: "A-31",
        title: "記録の保存先",
        status: "完成",
        body: "docs/A-31.mark.md",
        history: [{ seq: 2, at: "2026-11-02T00:00:00+00:00", before: {}, body_diff: [{ line: 3, now: ["記録の保存先と、持ち出し方を決める。"], before: ["記録の保存先を決める。"] }] }],
      },
    ],
    "docs.yaml",
  ),
  bodies: { "docs/A-30.mark.md": BODY_DIAGRAM, "docs/A-31.mark.md": BODY_REWRITTEN },
  changes: {
    last_seq: 2,
    turn_seq: 0,
    turn_at: null,
    sets: [
      { id: "V-2", at: "2026-11-02T00:00:00+00:00", summary: "目的を修正する", until_seq: 2, added: [], changed: ["A-31"] },
      { id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "資料を作る", until_seq: 1, added: [], changed: [] },
    ],
    pending: { added: [], changed: [] },
  },
} as unknown as MindmapData;

const respondLibraryData = () =>
  worker.use(
    http.get("*/api/records", () => HttpResponse.json(LIBRARY_DATA)),
    http.get("*/api/external-docs/:id/commit-check", () => HttpResponse.json({ uncommittable: null })),
  );

/** 図か差分を持つ資料の、画面の高さに収めた詳細パネル */
const libraryPanelOf = (id: string) => {
  const Panel = () => (
    <div className={classes.box}>
      <TabbedPanel id={id} index={buildIndex(LIBRARY_DATA)} />
    </div>
  );
  return Panel;
};

const DiffPanel = libraryPanelOf("A-31");

/** 本文の位置に読み込み中の表示を差し込んだ、jsdiff を読み込む途中の詳細パネル */
const DiffLoadingPanel = () => (
  <BodyLoadingSlot into="[data-body-view]" loading={<BodyLoading />}>
    <DiffPanel />
  </BodyLoadingSlot>
);

/** 差分の表示で jsdiff を待つ間（1 秒を超えたとき）。「描いた結果」「原文の差分」の切り替えの下に、mdmark を待つ間と同じ表示を出す */
export const DiffLibraryLoading: Story = {
  args: { path: "/?tab=docs&id=A-31&diff=V-2", screen: DiffLoadingPanel },
  beforeEach: () => {
    respondLibraryData();
    return stallLibrary("jsdiff");
  },
};

/** 差分の表示で jsdiff の待ちの上限を超えたとき。差分を表示できない旨の通知と、今の本文を出す（変更の色分けが残るのは今のコードの動作で、実装の工程で差分なしの本文に修正する） */
export const DiffLibraryFailed: Story = {
  args: { path: "/?tab=docs&id=A-31&diff=V-2", screen: DiffPanel },
  beforeEach: () => {
    respondLibraryData();
    return failLibrary("jsdiff");
  },
};

/** mermaid の待ちの上限を超えたとき。図の位置に通知と図の原文を出し、本文のほかの部分は描いたままにする */
export const DiagramLibraryFailed: Story = {
  args: { path: "/?tab=docs&id=A-30", screen: libraryPanelOf("A-30") },
  beforeEach: () => {
    respondLibraryData();
    return failLibrary("mermaid");
  },
};
