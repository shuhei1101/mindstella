// タスクの画面のストーリー。絞り込みのドロワーでプリセットを選択し、タグの条件（簡易・詳細）に入れる前後を並べる
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { TasksScreen } from "@/features/tasks/tasks/tasks-screen";
import { worker } from "@/testing/msw/browser";
import { STORY_RECORDS } from "@/testing/msw/story-records";
import { failLibrary, stallLibrary } from "@/testing/stalled-libraries";
import { InStoryRouter } from "@/testing/story-router";

const WithDrawer = () => <TasksScreen drawerOpen onCloseDrawer={() => undefined} />;
const WithoutDrawer = () => <TasksScreen drawerOpen={false} onCloseDrawer={() => undefined} />;

/** 画面の外枠と同じく窓の高さに収めたボード。ページの切り替えが下端に留まる場面に使用する */
const FramedBoard = () => (
  <div style={{ display: "flex", flexDirection: "column", height: "100dvh" }}>
    <WithoutDrawer />
  </div>
);

const respond = () => { worker.use(http.get("*/api/records", () => HttpResponse.json(STORY_RECORDS))); };

/** 除外を含む「画面の設計」の式 */
const EXPR = STORY_RECORDS.settings.presets[0]?.filter;

const NARROW = {
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};

const meta = {
  title: "Features/Tasks/TasksScreen",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  beforeEach: respond,
  args: { path: "/?tab=tasks", screen: WithDrawer },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** ドロワーの先頭にプリセットを件数つきで並べる。該当が 0 件の「通知」は破線の枠線で出す */
export const DrawerPresets: Story = {};

/** ドロワーで「廃止する画面」を選択した。簡易で表せる式のため、タグのチェックに「画面」「廃止」が入り、組み合わせが「すべて含む」になる */
export const DrawerPresetApplied: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: /廃止する画面/ }));
    await expect(await canvas.findByRole("button", { name: /廃止する画面/, pressed: true })).toBeInTheDocument();
  },
};

/** ドロワーで除外を含む「画面の設計」を選択した。タグの条件が詳細の表示になり、続けて編集できる */
export const DrawerExprPresetApplied: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: /画面の設計/ }));
    await expect(await canvas.findByRole("button", { name: /画面の設計/, pressed: true })).toBeInTheDocument();
  },
};

/** 「詳細」に切り替え、プリセットを使用せずにタグの条件を組む */
export const DrawerExprWriting: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("radio", { name: "詳細" }));
  },
};

/** 簡易で表せるプリセットを選択してドロワーを閉じた後の一覧。条件のチップは今のタグの絞り込みと同じ表示になる */
export const AfterPresetApplied: Story = { args: { path: `/?tab=tasks&f.tags=${encodeURIComponent("画面|廃止")}`, screen: WithoutDrawer } };

/** 除外を含む詳細の条件で絞った後の一覧。条件のチップに条件を文で出す */
export const AfterExprPresetApplied: Story = { args: { path: `/?tab=tasks&tx=${encodeURIComponent(JSON.stringify(EXPR))}`, screen: WithoutDrawer } };

/** 幅 390px のドロワー（除外を含む詳細の条件を選択した） */
export const DrawerExprNarrow: Story = { ...NARROW, args: { path: `/?tab=tasks&tx=${encodeURIComponent(JSON.stringify(EXPR))}` } };

/** ボード */
export const Board: Story = { args: { screen: WithoutDrawer } };

/** 完了のタスク 120 件と未着手のタスク 2 件。完了の列のみをページに分け、未着手の列にはページの切り替えを出さない */
const pagedTasks = [
  ...Array.from({ length: 120 }, (_, at) => ({ id: `T-${String(at + 1)}`, title: `完了した作業 ${String(at + 1)}`, status: "完了", task_type: "作業", tags: [], created: "2026-11-21T00:00:00+00:00", updated: "2026-11-21T00:00:00+00:00" })),
  ...[121, 122].map((n) => ({ id: `T-${String(n)}`, title: `これから着手する作業 ${String(n)}`, status: "未着手", task_type: "作業", tags: [], created: "2026-11-21T00:00:00+00:00", updated: "2026-11-21T00:00:00+00:00" })),
];

const respondPaged = () => { worker.use(http.get("*/api/records", () => HttpResponse.json({ ...STORY_RECORDS, tasks: pagedTasks }))); };

/** 状態の列ごとのページ。列の見出しは全てのページの件数を出し、番号は完了の列の下端に留まる */
export const BoardPaged: Story = { args: { screen: FramedBoard }, beforeEach: respondPaged };

/** 完了の列を 3 ページ目に切り替えた。未着手の列は変わらない */
export const BoardPagedTurned: Story = {
  args: { screen: FramedBoard },
  beforeEach: respondPaged,
  play: async ({ canvasElement }) => {
    const pager = within(await within(canvasElement).findByRole("navigation", { name: "完了の列のページ" }));
    await userEvent.click(await pager.findByRole("button", { name: "3 ページ" }));
    await expect(await within(canvasElement).findByText("完了した作業 120")).toBeInTheDocument();
    await expect(within(canvasElement).getByText("これから着手する作業 121")).toBeInTheDocument();
  },
};

/** mdmark を待つ間（1 秒以上）。ボードの位置に読み込み中の表示を出す。表示形式の切り替えと絞り込みは使用できる */
export const BoardLibraryLoading: Story = {
  args: { screen: WithoutDrawer },
  beforeEach: () => {
    respond();
    return stallLibrary({ name: "mdmark", elapsed: 2000 });
  },
};

/** mdmark を 10 秒以上待っている。同じ位置の文言を、時間がかかっていることを伝える文言に替える */
export const BoardLibrarySlow: Story = {
  args: { screen: WithoutDrawer },
  beforeEach: () => {
    respond();
    return stallLibrary({ name: "mdmark", elapsed: 11_000 });
  },
};

/** 待ちの上限を超えたとき。ボードの位置に、表示できない理由を出す */
export const BoardLibraryFailed: Story = {
  args: { screen: WithoutDrawer },
  beforeEach: () => {
    respond();
    return failLibrary("mdmark");
  },
};
