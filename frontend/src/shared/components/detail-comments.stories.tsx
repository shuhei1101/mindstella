// レビュー中のコメントの一覧のストーリー（件数・並び・修正・削除・長い本文と箇所）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, fn, userEvent, within } from "storybook/test";

import { DetailReviewComments } from "@/shared/components/detail-comments";
import type { ReviewItem } from "@/shared/core/comments";
import { buildIndex } from "@/shared/core/records";
import { writePrefs } from "@/shared/stores/prefs-store";
import { worker } from "@/testing/msw/browser";
import { RECORDS } from "@/testing/msw/handlers";

/** コメントの向け先 */
const TARGET = "D-1";

/** 上限の無い本文として描く文字数 */
const UNBOUNDED_BODY_LENGTH = 30_000;

/** 上限の無い件数として描く行の数 */
const MANY_ITEMS = 100;

/** 向け先へのレビュー中のコメント */
const commentOf = ({ number, body, loc = null }: { number: number; body: string; loc?: ReviewItem["loc"] }): ReviewItem => ({ id: `C-${String(number)}`, target: TARGET, loc, thread: null, body, created: "2026-12-06T05:00:00+00:00" });

/** 本文の箇所へのコメント・全体へのコメントを含む 3 件 */
const THREE = [
  commentOf({ number: 1, body: "比較する案を、もう 1 つ追加してほしい" }),
  commentOf({ number: 2, body: "この根拠の出典も記載してほしい", loc: { kind: "body", quote: "写しから戻す", prefix: "", suffix: "" } }),
  commentOf({ number: 3, body: "T-1 と同じ時期に決める" }),
];

/** コメントの応答を用意し、削除した行を次の応答から除く。並びの設定は終了時に元に戻す */
const respond = (comments: readonly ReviewItem[]) => () => {
  let items = [...comments];
  worker.use(
    http.get("*/api/comments", () => HttpResponse.json({ items, drafts: [] })),
    http.delete("*/api/comments/:id", ({ params }) => {
      const removed = items.find((item) => item.id === params["id"]);
      items = items.filter((item) => item !== removed);
      return HttpResponse.json({ ...removed, count: items.length });
    }),
  );
  writePrefs({ reviewOrder: null });
  return () => { writePrefs({ reviewOrder: null }); };
};

const meta = {
  title: "Shared/DetailReviewComments",
  component: DetailReviewComments,
  beforeEach: respond(THREE),
  args: { id: TARGET, view: "panel", titles: (id) => (id === "T-1" ? "移し替えの手順を記載する" : null), changeSets: () => null, index: buildIndex(RECORDS), onOpenItem: fn(), onOpenChangeSet: fn() },
} satisfies Meta<typeof DetailReviewComments>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 0 件。「レビュー中のコメントはありません。」を出す */
export const Empty: Story = { beforeEach: respond([]) };

/** 1 件。並びの切り替えを出さない */
export const One: Story = { beforeEach: respond(THREE.slice(0, 1)) };

/** 3 件の新しい順。見出しの右に「新しい順」のボタンを出す */
export const Newest: Story = {};

/** 「新しい順」を押した。古い順に並べ替え、ボタンを「古い順」にする */
export const Oldest: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "コメントの並び: 新しい順" }));
    await expect(await canvas.findByRole("button", { name: "コメントの並び: 古い順" })).toBeInTheDocument();
    await expect(canvas.getAllByRole("listitem")[0]).toHaveTextContent("比較する案を、もう 1 つ追加してほしい");
  },
};

/** 1 行を書き換えている。その行に「修正」「削除」を出さない */
export const Editing: Story = {
  beforeEach: respond(THREE.slice(0, 1)),
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "D-1 へのコメントを修正" }));
    await expect(await canvas.findByRole("textbox", { name: "D-1 へのコメントの本文" })).toHaveFocus();
    await expect(canvas.queryByRole("button", { name: "D-1 へのコメントを削除" })).toBeNull();
  },
};

/** 1 行を削除した。元の場所に「コメントを削除しました。」と「元に戻す」を出す */
export const Removed: Story = {
  beforeEach: respond(THREE.slice(0, 1)),
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "D-1 へのコメントを削除" }));
    await expect(await canvas.findByText("コメントを削除しました。")).toBeInTheDocument();
    await expect(canvas.getByRole("button", { name: "元に戻す" })).toBeInTheDocument();
  },
};

/** 上限の無い本文（30000 文字）。5 行まで畳み、「続きを表示」を出す */
export const LongBody: Story = { beforeEach: respond([commentOf({ number: 1, body: "長い本文。".repeat(UNBOUNDED_BODY_LENGTH / 5) })]) };

/** 長い箇所の名前。箇所を折り返し、「修正」「削除」を縮めない */
export const LongLocation: Story = { beforeEach: respond([commentOf({ number: 1, body: "この箇所を短くしてほしい", loc: { kind: "value", key: "切れ目の無い長い値の名前".repeat(20), quote: "箇所", prefix: "", suffix: "" } })]) };

/** 100 件。全ての行を並べ、見出しと行の幅を変えない */
export const ManyItems: Story = { beforeEach: respond(Array.from({ length: MANY_ITEMS }, (_, at) => commentOf({ number: at + 1, body: `${String(at + 1)} 件目のコメント` }))) };

/** 幅 390px の 3 件。行の中身とボタンが幅に収まる */
export const Narrow: Story = {
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};
