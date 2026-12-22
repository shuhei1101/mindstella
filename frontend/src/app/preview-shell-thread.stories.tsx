// プレビューの外枠のストーリー。コメントの一覧のパネルを開き、スレッドの「残す」の状態とデータの量の場面を並べて確認する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { delay, http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import type { Thread, ThreadKeep, ThreadPostData } from "@/shared/core/comments";
import { worker } from "@/testing/msw/browser";
import { RECORDS } from "@/testing/msw/handlers";
import { InStoryRouter } from "@/testing/story-router";

const THREAD_PATH = "/?panel=comments&thread=TH-1";
const LIST_PATH = "/?panel=comments";

const post = ({ at, author, body }: { at: number; author: ThreadPostData["author"]; body: string }): ThreadPostData => ({
  id: `TH-1-${String(at)}`,
  author,
  body,
  created: new Date(Date.UTC(2026, 9, 12, 1, at)).toISOString(),
  seen: true,
});

const THREAD: Thread = {
  id: "TH-1",
  status: "open",
  summary: "動画の題材の一覧",
  tags: ["資料"],
  target: "D-1",
  target_title: "D-1の題",
  loc: null,
  posts: [post({ at: 1, author: "user", body: "これまでに出た題材を一覧にしてほしい" }), post({ at: 2, author: "ai", body: "これまでに出た題材は次の 3 件です。\n\n- 自己紹介\n- 雑談\n- 作業の配信" })],
  events: [],
  keep: null,
};

const KEPT_BY_USER: ThreadKeep = { author: "user", created: "2026-10-12T02:10:00+00:00", reason: null };
const KEPT_BY_AI: ThreadKeep = { author: "ai", created: "2026-10-12T02:10:00+00:00", reason: "利用者が後で参照する一覧" };

/** 切れ目の無い文字と桁の多い数を含む長い文 */
const longText = (repeat: number): string => `${"利用者が後で参照する一覧のため、動画の公開が済むまでこのスレッドを残す。".repeat(repeat)}https://example.com/${"segment".repeat(20)} -12345678901234567890`;

const longThread = (repeat: number): Thread => ({
  ...THREAD,
  summary: longText(repeat),
  tags: ["画面の設計と操作の見直し", "資料"],
  posts: [post({ at: 1, author: "user", body: longText(repeat) }), post({ at: 2, author: "ai", body: longText(repeat) })],
  keep: { ...KEPT_BY_AI, reason: longText(repeat) },
});

/** 一覧に並べる、残している・残していない・クローズを混ぜたスレッド */
const manyThreads = (count: number): Thread[] =>
  Array.from({ length: count }, (_, at) => ({
    ...THREAD,
    id: `TH-${String(at + 1)}`,
    summary: `${String(at + 1)} 件目のスレッドの要約`,
    keep: at % 3 === 0 ? KEPT_BY_AI : at % 3 === 1 ? KEPT_BY_USER : null,
  }));

const manyPosts = (count: number): Thread => ({
  ...THREAD,
  tags: Array.from({ length: 20 }, (_, at) => `タグ${String(at + 1)}`),
  posts: Array.from({ length: count }, (_, at) => post({ at, author: at % 2 === 0 ? "user" : "ai", body: `${String(at + 1)} 件目の書き込み` })),
  keep: KEPT_BY_AI,
});

/** スレッドを配り、「残す」とクローズの書き換えを受けて次の読み取りに反映する */
const serve = (initial: Thread[]) => () => {
  let threads = initial;
  worker.use(
    http.get("*/api/records", () => HttpResponse.json(RECORDS)),
    http.get("*/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
    http.get("*/api/threads", () => HttpResponse.json({ threads })),
    http.patch("*/api/threads/:id", async ({ params, request }) => {
      const input = (await request.json()) as { status: Thread["status"]; keep?: boolean };
      threads = threads.map((one) => (one.id === params["id"] ? { ...one, status: input.status, keep: input.keep === true ? KEPT_BY_USER : null } : one));
      return HttpResponse.json({ id: params["id"], status: input.status, changed: true });
    }),
  );
};

const NARROW = {
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

const meta = {
  title: "App/PreviewShell/ThreadPanel",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  beforeEach: serve([THREAD]),
  args: { path: THREAD_PATH, screen: PreviewShell },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 残していないオープンのスレッド。見出しの上の行に「残す」と「クローズにする」を並べる */
export const Open: Story = {};

/** 利用者が「残す」を押した。ボタンが押した状態になり、並びの末尾に「あなたが残しました」と日時を出す（理由は無い） */
export const KeptByUser: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "残す" }));
    await expect(await canvas.findByRole("button", { name: "残す", pressed: true })).toHaveFocus();
    await expect(canvas.getByText("あなたが残しました")).toBeInTheDocument();
  },
};

/** AI が理由つきで残した。並びの末尾に「AI が残しました」と日時、その下に理由を出す */
export const KeptByAi: Story = { beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]) };

/** 残しているスレッドで「残す」をもう一度押して解除した。記録が並びから消え、画面に留まる */
export const Released: Story = {
  beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]),
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "残す", pressed: true }));
    await expect(await canvas.findByRole("button", { name: "残す", pressed: false })).toHaveFocus();
    await expect(canvas.queryByText("AI が残しました")).toBeNull();
  },
};

/** 「残す」の応答を待っている。1 秒を超えるとボタンの上に回るマーカーを出し、「クローズにする」も押せない */
export const KeepPending: Story = {
  beforeEach: () => {
    serve([THREAD])();
    worker.use(http.patch("*/api/threads/:id", async () => { await delay("infinite"); }));
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "残す" }));
    await expect(canvas.getByRole("button", { name: "クローズにする" })).toBeDisabled();
  },
};

/** 異常: サーバーにつながらず残せなかった。上の行の下に理由を出し、ボタンは押していない状態のままもう一度押せる */
export const KeepFailed: Story = {
  beforeEach: () => {
    serve([THREAD])();
    worker.use(http.patch("*/api/threads/:id", () => HttpResponse.error()));
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "残す" }));
    await expect(await canvas.findByRole("alert")).toHaveTextContent("残せませんでした。");
    await expect(canvas.getByRole("button", { name: "残す", pressed: false })).toBeEnabled();
  },
};

/** クローズのスレッド。「残す」を出さない */
export const Closed: Story = { beforeEach: serve([{ ...THREAD, status: "closed", events: [{ kind: "closed", author: "user", created: "2026-10-12T02:10:00+00:00", reason: null }] }]) };

/** スレッドの一覧。残しているスレッドの行の 2 行目に「残す」のマーカーを出す */
export const KeptInList: Story = { args: { path: LIST_PATH }, beforeEach: serve(manyThreads(3)) };

/** 長い要約・5 桁の ID・未読・「残す」・レビュー中の返信が重なった行。マーカーの文字を折り返さず、収まらないマーカーは次の行へ送る */
export const LongTextInList: Story = {
  args: { path: LIST_PATH },
  beforeEach: () => {
    const thread = longThread(3);
    serve([{ ...thread, id: "TH-12345", target: "D-12345", posts: thread.posts.map((one) => ({ ...one, seen: false })) }])();
    worker.use(http.get("*/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", target: null, loc: null, thread: "TH-12345", body: "確認します", created: "2026-10-12T03:00:00+00:00" }], drafts: [] })));
  },
};

/** 幅 390px で、AI が残したスレッド */
export const Narrow: Story = { ...NARROW, beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]) };

/** 幅 320px（パネルを最も狭めた幅）。「一覧へ戻る」をアイコンだけにし、3 つのボタンを 1 行に収める */
export const Narrowest: Story = {
  parameters: { viewport: { options: { narrowest: { name: "幅 320px", styles: { width: "320px", height: "700px" } } } } },
  globals: { viewport: { value: "narrowest", isRotated: false } },
  beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]),
};

/** 長い理由・長い要約・長い書き込み。理由は並びの中で折り返す */
export const LongText: Story = { beforeEach: serve([longThread(3)]) };

/** 書き込み 100 件・タグ 20 個の末尾に「残す」の記録を出す */
export const Many: Story = { beforeEach: serve([manyPosts(100)]) };

/** 上限を超える長さの理由と、残しているスレッドを含む 500 件の一覧を持つスレッド */
export const OverLimit: Story = { beforeEach: serve([longThread(30), ...manyThreads(500).slice(1)]) };

/** 500 件の一覧に「残す」のマーカーが混ざる */
export const OverLimitList: Story = { args: { path: LIST_PATH }, beforeEach: serve([longThread(30), ...manyThreads(500).slice(1)]) };

/** スレッドが 1 件も無い一覧 */
export const Empty: Story = { args: { path: LIST_PATH }, beforeEach: serve([]) };
