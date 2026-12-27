// プレビューの外枠のストーリー。コメントの一覧のパネルを開き、スレッドの「保持」の状態とデータの量の場面を並べて確認する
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

/** 一覧に並べる、保持している・保持していない・クローズを混ぜたスレッド */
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

/** スレッドを配り、「保持」とクローズの書き換えを受けて次の読み取りに反映する */
const serve = (initial: Thread[]) => () => {
  let threads = initial;
  worker.use(
    http.get("*/api/records", () => HttpResponse.json(RECORDS)),
    http.get("*/api/comments", () => HttpResponse.json({ items: [], drafts: [] })),
    http.get("*/api/threads", () => HttpResponse.json({ threads })),
    http.patch("*/api/threads/:id", async ({ params, request }) => {
      const input = (await request.json()) as { status: Thread["status"] | "keep" };
      const kept = input.status === "keep";
      const status = input.status === "keep" ? "open" : input.status;
      threads = threads.map((one) => (one.id === params["id"] ? { ...one, status, keep: kept ? KEPT_BY_USER : null } : one));
      return HttpResponse.json({ id: params["id"], status, kept, changed: true });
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

/** 保持していないオープンのスレッド。見出しの上の行に「保持」と「クローズにする」を並べる */
export const Open: Story = {};

/** 利用者が「保持」を押した。ボタンが押した状態になり、並びの末尾に「あなたが保持しました」と日時を出す（理由は無い） */
export const KeptByUser: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "保持" }));
    await expect(await canvas.findByRole("button", { name: "保持", pressed: true })).toHaveFocus();
    await expect(canvas.getByText("あなたが保持しました")).toBeInTheDocument();
  },
};

/** AI が理由つきで保持した。並びの末尾に「AI が保持しました」と日時、その下に理由を出す */
export const KeptByAi: Story = { beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]) };

/** 保持しているスレッドで「保持」をもう一度押して解除した。記録が並びから消え、画面に留まる */
export const Released: Story = {
  beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]),
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "保持", pressed: true }));
    await expect(await canvas.findByRole("button", { name: "保持", pressed: false })).toHaveFocus();
    await expect(canvas.queryByText("AI が保持しました")).toBeNull();
  },
};

/** 「保持」の応答を待っている。1 秒を超えるとボタンの上に回るマーカーを出し、「クローズにする」も押せない */
export const KeepPending: Story = {
  beforeEach: () => {
    serve([THREAD])();
    worker.use(http.patch("*/api/threads/:id", async () => { await delay("infinite"); }));
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "保持" }));
    await expect(canvas.getByRole("button", { name: "クローズにする" })).toBeDisabled();
  },
};

/** 異常: サーバーにつながらず保持できなかった。上の行の下に理由を出し、ボタンは押していない状態のままもう一度押せる */
export const KeepFailed: Story = {
  beforeEach: () => {
    serve([THREAD])();
    worker.use(http.patch("*/api/threads/:id", () => HttpResponse.error()));
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "保持" }));
    await expect(await canvas.findByRole("alert")).toHaveTextContent("保持できませんでした。");
    await expect(canvas.getByRole("button", { name: "保持", pressed: false })).toBeEnabled();
  },
};

/** 異常: サーバーにつながらず保持を解除できなかった。上の行の下に理由を出し、保持したままもう一度押せる */
export const ReleaseFailed: Story = {
  beforeEach: () => {
    serve([{ ...THREAD, keep: KEPT_BY_AI }])();
    worker.use(http.patch("*/api/threads/:id", () => HttpResponse.error()));
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "保持", pressed: true }));
    await expect(await canvas.findByRole("alert")).toHaveTextContent("保持を解除できませんでした。");
    await expect(canvas.getByRole("button", { name: "保持", pressed: true })).toBeEnabled();
  },
};

/** クローズのスレッド。「保持」を出さない */
export const Closed: Story = { beforeEach: serve([{ ...THREAD, status: "closed", events: [{ kind: "closed", author: "user", created: "2026-10-12T02:10:00+00:00", reason: null }] }]) };

/** スレッドの一覧。保持しているスレッドの行の 2 行目に「保持中」のマーカーを出す */
export const KeptInList: Story = { args: { path: LIST_PATH }, beforeEach: serve(manyThreads(3)) };

/** 長い要約・5 桁の ID・未読・「保持中」・レビュー中の返信が重なった行。マーカーの文字を折り返さず、収まらないマーカーは次の行へ送る */
export const LongTextInList: Story = {
  args: { path: LIST_PATH },
  beforeEach: () => {
    const thread = longThread(3);
    serve([{ ...thread, id: "TH-12345", target: "D-12345", posts: thread.posts.map((one) => ({ ...one, seen: false })) }])();
    worker.use(http.get("*/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", target: null, loc: null, thread: "TH-12345", body: "確認します", created: "2026-10-12T03:00:00+00:00" }], drafts: [] })));
  },
};

/** 幅 390px で、AI が保持したスレッド */
export const Narrow: Story = { ...NARROW, beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]) };

/** 幅 320px（パネルを最も狭めた幅）。「一覧へ戻る」をアイコンだけにし、3 つのボタンを 1 行に収める */
export const Narrowest: Story = {
  parameters: { viewport: { options: { narrowest: { name: "幅 320px", styles: { width: "320px", height: "700px" } } } } },
  globals: { viewport: { value: "narrowest", isRotated: false } },
  beforeEach: serve([{ ...THREAD, keep: KEPT_BY_AI }]),
};

/** 長い理由・長い要約・長い書き込み。理由は 5 行までに畳み、「続きを表示」で全文を開く */
export const LongText: Story = { beforeEach: serve([longThread(3)]) };

/** 長い理由を「続きを表示」で開いた */
export const LongReasonOpened: Story = {
  beforeEach: serve([{ ...longThread(3), posts: THREAD.posts }]),
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "保持した理由の続きを表示" }));
    await expect(await canvas.findByRole("button", { name: "保持した理由の本文を折りたたむ" })).toBeInTheDocument();
  },
};

/** 書き込み 100 件・タグ 20 個の末尾に保持の記録を出す */
export const Many: Story = { beforeEach: serve([manyPosts(100)]) };

/** 上限を超える長さの理由と、保持しているスレッドを含む 500 件の一覧を持つスレッド */
export const OverLimit: Story = { beforeEach: serve([longThread(30), ...manyThreads(500).slice(1)]) };

/** 500 件の一覧に「保持中」のマーカーが混ざる */
export const OverLimitList: Story = { args: { path: LIST_PATH }, beforeEach: serve([longThread(30), ...manyThreads(500).slice(1)]) };

/** 120 件の一覧の 1 ページ目。一覧と「新規スレッド」の間に、件数とページの番号を留める */
export const PagedList: Story = { args: { path: LIST_PATH }, beforeEach: serve(manyThreads(120)) };

/** 120 件の一覧を最後のページに切り替えた。行が少なくても、ページの切り替えの位置は変わらない */
export const PagedListLast: Story = {
  args: { path: LIST_PATH },
  beforeEach: serve(manyThreads(120)),
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "3 ページ" }));
    await expect(await canvas.findByText("120 件中 101〜120 件")).toBeVisible();
  },
};

/** 新規スレッドの入力を開いた。ページの切り替えは、一覧と入力の間に留まる */
export const PagedListComposing: Story = {
  args: { path: LIST_PATH },
  beforeEach: serve(manyThreads(120)),
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "新規スレッド" }));
    await expect(await canvas.findByRole("textbox", { name: "新規スレッド" })).toHaveFocus();
  },
};

/** スレッドが 1 件も無い一覧 */
export const Empty: Story = { args: { path: LIST_PATH }, beforeEach: serve([]) };
