// プレビューの外枠の中で、一覧のページの切り替えと画面の下の通知を同時に出すストーリー
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import type { Thread } from "@/shared/core/comments";
import { worker } from "@/testing/msw/browser";
import { RECORDS } from "@/testing/msw/handlers";
import { InStoryRouter } from "@/testing/story-router";

const CREATED = "2026-12-26T00:00:00+00:00";

/** 3 件に 1 件が完成の資料 240 件 */
const DOCS = Array.from({ length: 240 }, (_, at) => ({ id: `A-${String(at + 1)}`, title: `資料 ${String(at + 1)} の比較`, status: at % 3 === 0 ? "完成" : "確認中", kind: "比較", tags: [], created: CREATED, updated: CREATED, body: "本文" }));

const FAILURE = "書き込めません";

const meta = {
  title: "App/PreviewShell/ListPager",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  args: { path: "/?tab=docs&sort=id", screen: PreviewShell },
  beforeEach: () => {
    worker.use(
      http.get("*/api/records", () => HttpResponse.json({ ...RECORDS, docs: DOCS })),
      http.post("*/api/favorites", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: FAILURE }, { status: 500, headers: { "Content-Type": "application/problem+json" } })),
    );
  },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** お気に入りに登録できなかった通知を出す（6 秒で消える） */
const failFavorite: NonNullable<Story["play"]> = async ({ canvasElement }) => {
  const canvas = within(canvasElement);
  await userEvent.click((await canvas.findAllByRole("button", { name: /をお気に入りに登録$/ }))[0] as HTMLElement);
  await expect(await canvas.findByRole("alert")).toHaveTextContent("お気に入りを変更できませんでした。");
};

const THREADS: Thread[] = Array.from({ length: 120 }, (_, at) => ({ id: `TH-${String(at + 1)}`, status: "open", summary: `${String(at + 1)} 件目のスレッドの要約`, tags: [], target: null, target_title: null, loc: null, posts: [{ id: `TH-${String(at + 1)}-1`, author: "ai", body: "確認しました", created: CREATED, seen: true }], events: [], keep: null }));

/** 通知を出してから、コメントの一覧を開く */
const failFavoriteThenOpenComments: NonNullable<Story["play"]> = async (context) => {
  await failFavorite(context);
  const canvas = within(context.canvasElement);
  await userEvent.click(canvas.getByRole("button", { name: /^コメント/ }));
  await expect(await canvas.findByRole("navigation", { name: "スレッドの一覧のページ" })).toBeVisible();
};

/** カードの一覧。通知はページの切り替えの上に出し、番号と重ねない */
export const NoticeOnCards: Story = { play: failFavorite };

/** ボード。通知は状態の列のページの切り替えの上に出す */
export const NoticeOnBoard: Story = { args: { path: "/?tab=docs&view=board&sort=id" }, play: failFavorite };

const NARROW = {
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

const serveThreads: NonNullable<Story["beforeEach"]> = () => {
  worker.use(http.get("*/api/comments", () => HttpResponse.json({ items: [], drafts: [] })), http.get("*/api/threads", () => HttpResponse.json({ threads: THREADS })));
};

/** 幅 390px のコメントの一覧。通知はスレッドの一覧のページの切り替えの上に出す */
export const NoticeOnThreads: Story = { ...NARROW, beforeEach: serveThreads, play: failFavoriteThenOpenComments };

/** 幅 390px で新規スレッドの入力を開いている。入力の高さによらず、通知はページの切り替えの上に出す */
export const NoticeOnThreadsComposing: Story = {
  ...NARROW,
  beforeEach: serveThreads,
  play: async (context) => {
    await failFavoriteThenOpenComments(context);
    await userEvent.click(within(context.canvasElement).getByRole("button", { name: "新規スレッド" }));
  },
};
