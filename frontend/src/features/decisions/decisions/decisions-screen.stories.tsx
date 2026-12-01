// 検討事項の画面のストーリー。案を選んだ検討事項（送信前・送信済み）の案の選択のマーカーと、コメントのマーカーを、ボードと表で並べる。データの量の場面を加える
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";

import { DecisionsScreen } from "@/features/decisions/decisions/decisions-screen";
import { worker } from "@/testing/msw/browser";
import { RECORDS } from "@/testing/msw/handlers";
import { InStoryRouter } from "@/testing/story-router";

const Screen = () => <DecisionsScreen drawerOpen={false} onCloseDrawer={() => undefined} />;

const OPTIONS = [
  { key: "A", content: "セルの番地で指す" },
  { key: "B", content: "列の名前で指す", recommended: true, reason: "参照が壊れない" },
];

const SENT = { user_choice: { key: "B", at: "2026-11-30T00:00:00+00:00" } };

const decision = ({ n, title, extra = {} }: { n: number; title: string; extra?: Record<string, unknown> }) => ({ id: `D-${String(n)}`, title, status: "未決定", options: OPTIONS, tags: [{ name: "画面" }], ...extra });

/** D-1 は送信前の案の選択とコメント、D-2 は送信済みの利用者の選択、D-3 は何も無い、D-4 はコメントだけを持つ */
const DECISIONS = [decision({ n: 1, title: "計算式の参照の書き方" }), decision({ n: 2, title: "記録の保存先", extra: SENT }), decision({ n: 3, title: "通知の送り先" }), decision({ n: 4, title: "表示の既定" })];

const LONG_DECISIONS = [
  decision({ n: 1, title: "話し合いの記録を端末の外へ持ち出すときの保存先と、持ち出した記録を別の端末で読み込み直すときの手順の決め方（https://example.com/very/long/path/without/any/breaks を含む）" }),
  decision({ n: 2, title: "長い英字を含む検討事項 ChoiceMarkerAndCommentMarkerOnTheSameRowWithLongTitle", extra: SENT }),
  decision({ n: 3, title: "短い検討事項" }),
];

/** 件数の場面の検討事項。2 件に 1 件が送信済みの利用者の選択を持つ */
const decisionsOf = (count: number) => Array.from({ length: count }, (_, at) => decision({ n: at + 1, title: `検討事項 ${String(at + 1)} の比較`, extra: at % 2 === 1 ? SENT : {} }));

/** 送信前の案の選択とコメントのレビュー中の書き込み */
const review = ({ choices, comments }: { choices: string[]; comments: string[] }) => ({
  items: [
    ...choices.map((target, at) => ({ id: `C-${String(at + 1)}`, target, loc: null, thread: null, body: null, choice: { key: "B" }, created: "2026-11-30T00:00:00+00:00" })),
    ...comments.map((target, at) => ({ id: `C-${String(at + 100)}`, target, loc: null, thread: null, body: "コメント", created: "2026-11-30T00:00:00+00:00" })),
  ],
  drafts: [],
});

const NONE = review({ choices: [], comments: [] });

/** 記録の検討事項とレビュー中の書き込みを返却する */
const prepare = ({ decisions, comments }: { decisions: unknown[]; comments: ReturnType<typeof review> }) => () => {
  worker.use(
    http.get("*/api/records", () => HttpResponse.json({ ...RECORDS, decisions })),
    http.get("*/api/comments", () => HttpResponse.json(comments)),
  );
};

const TABLE = "/?tab=decisions&view=table&sort=id";

const meta = {
  title: "Features/Decisions/DecisionsScreen",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  beforeEach: prepare({ decisions: DECISIONS, comments: review({ choices: ["D-1"], comments: ["D-1", "D-4"] }) }),
  args: { path: "/?tab=decisions&view=board&sort=id", screen: Screen },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** ボード。送信前の案の選択の D-1 と送信済みの D-2 のカードに案の選択のマーカー、コメントを持つ D-1・D-4 にコメントのマーカーを出す */
export const Board: Story = {};

/** 表。タイトルの右に案の選択のマーカーとコメントのマーカーを並べる */
export const Table: Story = { args: { path: TABLE } };

/** 長い（データの量の場面）。長いタイトルと切れ目の無い英字の右に、案の選択のマーカーとコメントのマーカーが付く */
export const LongText: Story = { beforeEach: prepare({ decisions: LONG_DECISIONS, comments: review({ choices: ["D-1"], comments: ["D-1", "D-2"] }) }), args: { path: TABLE } };

/** 長い（ボード） */
export const LongTextBoard: Story = { beforeEach: prepare({ decisions: LONG_DECISIONS, comments: review({ choices: ["D-1"], comments: ["D-1", "D-2"] }) }) };

/** 多い（データの量の場面）。検討事項が 20 件で、半分が案の選択を持つ */
export const Many: Story = { beforeEach: prepare({ decisions: decisionsOf(20), comments: NONE }), args: { path: TABLE } };

/** 上限を超える（データの量の場面）。検討事項が 500 件 */
export const OverLimit: Story = { beforeEach: prepare({ decisions: decisionsOf(500), comments: NONE }), args: { path: TABLE } };

/** 空（データの量の場面）。検討事項が 0 件 */
export const Empty: Story = { beforeEach: prepare({ decisions: [], comments: NONE }) };

/** 詳細パネルで D-2 を開いている間のボード。D-2 のカードを選択中の強調で示す */
export const SelectedInBoard: Story = { args: { path: "/?tab=decisions&view=board&sort=id&id=D-2" } };

/** 詳細パネルで D-2 を開いている間の表。D-2 の行を選択中の強調で示す */
export const SelectedInTable: Story = { args: { path: `${TABLE}&id=D-2` } };
