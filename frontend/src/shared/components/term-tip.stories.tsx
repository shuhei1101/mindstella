// 本文のマーカーのツールチップのストーリー（部品設計『本文のマーカーのツールチップ.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { fn, waitFor } from "storybook/test";

import { TermTip } from "@/shared/components/term-tip";
import type { Item } from "@/shared/core/records";
import type { TermTipEntry } from "@/shared/core/term-tips";

/** ストーリーの引数（マーカーを配置する本文の段落の上の余白を追加したもの。マーカーはストーリーが本文の中に配置する） */
type Args = { entries: TermTipEntry[]; pinned?: boolean; markTop: string };

/** 見本の項目を作る */
const item = ({ id, title, extra = {} }: { id: string; title: string; extra?: Partial<Item> }): Item => ({ id, title, created: "2026-10-01T00:00:00+00:00", updated: "2026-10-01T00:00:00+00:00", ...extra });

/** 用語 1 件 */
const term: TermTipEntry = { kind: "terms", item: item({ id: "G-1", title: "特殊効果", extra: { meaning: "画面に重ねる演出" } }) };

/** 資料 6 件（説明つき） */
const docs: TermTipEntry[] = [
  ["A-2", "特殊効果のスキーマ", "特殊効果の設定ファイルのキーと型"],
  ["A-3", "炎ノード", "炎を揺らしながら画面の下から重ねるノード"],
  ["A-4", "煙ノード", "薄い煙を流して奥行きを出すノード"],
  ["A-5", "光の粒ノード", "光の粒を散らして画面を明るく見せるノード"],
  ["A-6", "画面の揺れノード", "大きな出来事のときに画面全体を短く揺らすノード"],
  ["A-7", "特殊効果の重ね順の決め方", "複数のノードを重ねるときの前後の決め方と、同じ順のときの扱い"],
].map(([id = "", title = "", description = ""]) => ({ kind: "docs", item: item({ id, title, extra: { description } }) }));

/** 調査 1 件 */
const research: TermTipEntry = {
  kind: "research",
  item: item({ id: "R-1", title: "特殊効果を重ねたときの描画の負荷", extra: { description: "ノードを 1～8 個重ねたときの、OBS のブラウザソースのフレームレートの測り方と結果" } }),
};

/** 用語 1・資料 6・調査 1 に一致したマーカーの項目 */
const many: TermTipEntry[] = [term, ...docs, research];

/** 資料の n 番目 */
const docAt = (index: number): TermTipEntry => docs[index] ?? term;

/** 本文のマーカー（`a.term`）を持つ本文を配置し、そのマーカーにツールチップを付ける */
const Host = ({ entries, pinned = false, markTop }: Args) => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  return (
    <div className="md">
      <p style={{ marginTop: markTop }}>
        配信の画面に重ねる
        <a ref={setAnchor} className="term" href="#tt-mark">
          特殊効果
        </a>
        を、ノードをつないで組み立てる。
      </p>
      {anchor === null ? null : <TermTip entries={entries} anchor={anchor} pinned={pinned} on={{ open: fn(), close: fn() }} />}
    </div>
  );
};

/** ツールチップが開くまで待って返却する */
const opened = async (canvas: HTMLElement): Promise<HTMLElement> =>
  waitFor(() => {
    const tip = canvas.querySelector<HTMLElement>("[popover]");
    if (tip === null || !tip.matches(":popover-open")) throw new Error("ツールチップがまだ開いていません");
    return tip;
  });

const meta = {
  title: "Shared/TermTip",
  component: Host,
  args: { entries: [term], pinned: false, markTop: "45vh" },
} satisfies Meta<typeof Host>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 用語だけに一致したマーカー。今と同じく用語・ID・意味だけを出し、リンクを持たない */
export const TermOnly: Story = {};

/** 用語・資料・調査に 1 件ずつ一致したマーカー。種類ごとの見出しと区切り線で分け、全てのタイトルがリンクになる */
export const Few: Story = { args: { entries: [term, docAt(0), research] } };

/** 資料 1 件だけに一致したマーカー。「資料 1」の見出しの下に 1 件 */
export const DocOnly: Story = { args: { entries: [docAt(0)] } };

/** 説明を持たない資料。タイトルと ID だけを出す */
export const NoDescription: Story = { args: { entries: [term, { kind: "docs", item: item({ id: "A-9", title: "演出の一覧" }) }, docAt(1)] } };

/** 用語 1・資料 6・調査 1 に一致したマーカー。最大の高さ（360px）で止まり、中をスクロールして末尾の調査まで読み込める */
export const Many: Story = {
  args: { entries: many, markTop: "60vh" },
  play: async ({ canvasElement }) => {
    const tip = await opened(canvasElement);
    // 中を末尾までスクロールして見せる
    requestAnimationFrame(() => {
      tip.scrollTop = tip.scrollHeight;
    });
  },
};

/** マーカーの上に収まらない。マーカーの下に出す */
export const Below: Story = { args: { entries: many, markTop: "8px" } };

/** 上下どちらにも収まらない。広い側（上）に出してその高さに縮め、下端をマーカーに留める */
export const Shrunk: Story = {
  args: { entries: many, markTop: "62vh" },
  parameters: {
    viewport: {
      options: { short: { name: "高さ 420px", styles: { width: "1000px", height: "420px" } } },
    },
  },
  globals: { viewport: { value: "short", isRotated: false } },
};

/** 用語 2 件だけに一致したマーカー（ある用語のタイトルが別の用語の別名と同じ）。「用語 2」の見出しの下に 2 件を区切り線で分けて並べ、それぞれ用語・ID・意味を出してタイトルをリンクにする */
export const SeveralTerms: Story = {
  args: { entries: [term, { kind: "terms", item: item({ id: "G-2", title: "演出効果", extra: { meaning: "特殊効果の別の言い方として使う用語" } }) }] },
};

/** マーカーから Tab で中の最初のリンクへ移った。マーカーの色の輪でフォーカスを示す */
export const LinkFocus: Story = {
  args: { entries: [term, docAt(0), docAt(1), research], pinned: true },
  play: async ({ canvasElement }) => {
    (await opened(canvasElement)).querySelector<HTMLElement>("a.tt-link")?.focus();
  },
};

/** 用語 1 件のみに一致し、意味が最大の高さ（360px）に収まらないマーカー。ツールチップへ移った。マーカーの色の輪でフォーカスを示し、キーボードで中をスクロールして末尾まで参照できる */
export const LongTerm: Story = {
  args: { entries: [{ kind: "terms", item: item({ id: "G-3", title: "特殊効果", extra: { meaning: "画面に重ねる演出。配信の途中で視聴者の反応に合わせて強さを変え、複数を重ねる場合は前後の順を決める。".repeat(20) } }) }], markTop: "60vh" },
  play: async ({ canvasElement }) => {
    const tip = await opened(canvasElement);
    // 開いた後に高さが決まり、中身が収まらないと分かるまで待つ
    await waitFor(() => { if (!tip.matches("[tabindex='0']")) throw new Error("ツールチップがまだフォーカスを受けません"); });
    tip.focus();
  },
};

/** 長いタイトル・説明を幅 390px で出す。折り返し、画面の端から 8px の内側に収める */
export const LongNarrow: Story = {
  args: {
    entries: [
      term,
      {
        kind: "docs",
        item: item({
          id: "A-10",
          title: "配信の途中で視聴者のコメントの量に合わせて特殊効果の強さを上げ下げするときの閾値と、急に変えないための遅らせ方",
          extra: { description: "コメントの量を 10 秒ごとに数え、閾値をまたいだときだけ強さを 1 段ずつ変える" },
        }),
      },
      docAt(1),
    ],
  },
  parameters: {
    viewport: {
      options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } },
    },
  },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

/** 本文の項目の ID（未決定の検討事項 D-3）に乗せた。1 行目にタイトルと ID、2 行目に「検討事項」・状態のマーカー・「未決定」を出し、リンクを持たない */
export const ItemId: Story = { args: { entries: [{ kind: "item", itemKind: "decisions", item: item({ id: "D-3", title: "保存先の決め方", extra: { status: "未決定" } }) }] } };

/** 本文のスレッドの ID（オープンの TH-2）に乗せた。1 行目にスレッドのタイトルと ID、2 行目に「スレッド」・状態のマーカー・「オープン」を出し、リンクを持たない */
export const ThreadId: Story = { args: { entries: [{ kind: "thread", id: "TH-2", title: "トップバーの見直し", status: "open" }] } };

/** 状態を持たない資料の ID。2 行目は「資料」だけ */
export const ItemIdWithoutStatus: Story = { args: { entries: [{ kind: "item", itemKind: "docs", item: item({ id: "A-4", title: "話し合いの進め方の手引き" }) }] } };

/** 取り下げた調査の ID。2 行目の状態の後ろに「取り下げ」を同じ間隔で並べる */
export const ItemIdWithdrawn: Story = {
  args: { entries: [{ kind: "item", itemKind: "research", item: item({ id: "R-2", title: "描画の負荷の測り方", extra: { status: "完了", withdrawn: true } }) }] },
};
