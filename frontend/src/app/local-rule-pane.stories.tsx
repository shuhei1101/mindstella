// ローカルルールのペインのストーリー。トップバーのボタンで右のペインに CLAUDE.md を開き、本文・保存待ちの編集・書き込めない理由は MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import { LOCAL_RULE_TARGET, type BlockedEdit } from "@/shared/core/edits";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { worker } from "@/testing/msw/browser";
import { LOCAL_RULE } from "@/testing/msw/handlers";
import { InStoryRouter } from "@/testing/story-router";

/** 決まりを n 行持つローカルルールの本文 */
const localRuleWithRows = (count: number, rule: string) =>
  ["# ローカルルール", "", "| 対象 | 決まり | 出典 |", "| --- | --- | --- |", ...Array.from({ length: count }, (_, at) => `| 対象${String(at + 1)} | ${rule}${String(at + 1)} | S-${String(at + 1)} |`), ""].join("\n");

/** 溜めた本文（決まりを 1 行置き換えた） */
const STAGED_RULE = LOCAL_RULE.replace("| 資料 | 出典の無い数字は資料に入れない | D-1 |\n", "| 検討事項 | 案は 3 つまでに絞る | S-2 |\n");

/** 長い・上限を超える場面の、切れ目の無い決まりの文 */
const LONG_RULE = `資料に載せる図は左から右へ描き、ノードの名前は記録の用語集のタイトルにそろえ、${"凡例と注釈を図の下に置いて読み手が図だけで意味をたどれるようにする".repeat(3)}`;
const OVER_PATH = `docs/${"very-long-folder-name-without-any-breaks-".repeat(8)}rule.md`;

/** ローカルルールの保存待ちの編集 */
const LOCAL_RULE_EDIT = { id: "E-1", target: LOCAL_RULE_TARGET, op: "set", key: "body", value: STAGED_RULE, before: LOCAL_RULE, created: "2026-12-04T05:00:00+00:00" };

type RespondOptions = { content?: string | null; edits?: object[]; blocked?: BlockedEdit[] };

const respond = ({ content = LOCAL_RULE, edits = [], blocked = [] }: RespondOptions = {}) => {
  useEditSessionStore.getState().setBlocked(blocked);
  worker.use(
    http.get("*/api/local-rule", () => HttpResponse.json({ content })),
    http.get("*/api/edits", () => HttpResponse.json({ items: edits, count: edits.length })),
  );
};

const meta = {
  title: "App/PreviewShell/LocalRulePane",
  component: InStoryRouter,
  args: { path: "/?tab=decisions&rule=1", screen: PreviewShell },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** トップバーの「ローカルルール」のボタンで開いた。CLAUDE.md の本文を描いて表示する */
export const Shown: Story = { beforeEach: () => { respond(); } };

/** ペインを閉じている。トップバーの「ローカルルール」のボタンを押すと開く */
export const Closed: Story = {
  args: { path: "/?tab=decisions" },
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "ローカルルール（CLAUDE.md）" }));
    await expect(await canvas.findByRole("complementary", { name: "ローカルルール" })).toBeInTheDocument();
  },
};

/** 項目追加のパネルに替わった右のペインで、トップバーの「ローカルルール」のボタンを 1 回押すと、項目追加を閉じてローカルルールを開く */
export const FromAdding: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "検討事項の項目を追加" }));
    await expect(await canvas.findByRole("complementary", { name: "検討事項を追加" })).toBeInTheDocument();
    await expect(canvas.queryByRole("complementary", { name: "ローカルルール" })).not.toBeInTheDocument();
    await userEvent.click(canvas.getByRole("button", { name: "ローカルルール（CLAUDE.md）" }));
    await expect(await canvas.findByRole("complementary", { name: "ローカルルール" })).toBeInTheDocument();
    await expect(canvas.queryByRole("complementary", { name: "検討事項を追加" })).not.toBeInTheDocument();
  },
};

/** 「編集」を押した。CLAUDE.md の本文を Markdown のまま入力欄に出す */
export const Editing: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "編集" }));
    await expect(canvas.getByLabelText("ローカルルールの本文")).toHaveValue(LOCAL_RULE);
  },
};

/** 編集を保存待ちに溜めた。溜めた本文を描き、ペインの見出しとトップバーのボタンに保存待ちのマーカーを出す */
export const Staged: Story = { beforeEach: () => { respond({ edits: [LOCAL_RULE_EDIT] }); } };

/** 異常: 溜めた後に CLAUDE.md が書き換わった。書き込めない理由と、編集を取り消すボタンを出す */
export const Blocked: Story = {
  beforeEach: () => {
    respond({ content: `${LOCAL_RULE}| 検討事項 | 案は 3 つまでに絞る | S-2 |\n`, edits: [LOCAL_RULE_EDIT], blocked: [{ id: "E-1", reason: "changed", detail: "保存待ちに溜めた後に CLAUDE.md が書き換わったため、書き込めません。編集を取り消して、今の本文から編集してください。", refs: [] }] });
  },
};

/** 異常: CLAUDE.md を読み込めない。読み込めない旨を出す */
export const LoadFailed: Story = {
  beforeEach: () => {
    respond();
    worker.use(http.get("*/api/local-rule", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "CLAUDE.md を読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })));
  },
};

/** 長い: 切れ目の無い長い決まりを持つ */
export const LongText: Story = { beforeEach: () => { respond({ content: localRuleWithRows(3, LONG_RULE) }); } };

/** 多い: 決まりを 40 行持つ */
export const Many: Story = { beforeEach: () => { respond({ content: localRuleWithRows(40, "決まり") }); } };

/** 上限を超える: 切れ目の無い長いパスの決まりを 120 行持つ */
export const OverLimit: Story = { beforeEach: () => { respond({ content: localRuleWithRows(120, `${OVER_PATH} の決まり`) }); } };

/** 空: CLAUDE.md が無い。空の表示と「編集」を出す */
export const Empty: Story = { beforeEach: () => { respond({ content: null }); } };
