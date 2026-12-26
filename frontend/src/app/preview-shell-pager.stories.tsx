// プレビューの外枠の中で、一覧のページの切り替えと画面の下の通知を同時に出すストーリー
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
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

/** カードの一覧。通知はページの切り替えの上に出し、番号と重ねない */
export const NoticeOnCards: Story = { play: failFavorite };

/** ボード。通知は状態の列のページの切り替えの上に出す */
export const NoticeOnBoard: Story = { args: { path: "/?tab=docs&view=board&sort=id" }, play: failFavorite };
