// ルールのペインのモック（#1074）。右のペインで、ローカルルール（CLAUDE.local.md）とワークスペースルール（CLAUDE.md。原本へのリンク）を切り替えて表示する。2 つのルールの応答は MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import { LOCAL_RULE_TARGET, WORKSPACE_RULE_TARGET } from "@/shared/core/edits";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { worker } from "@/testing/msw/browser";
import { InStoryRouter } from "@/testing/story-router";

const LOCAL_RULE = `# ローカルルール

## 暫定ルール

| 区分 | ルール | 削除条件 |
| --- | --- | --- |
| 資料 | 図は左から右へ描く | 図の描き方を規約に追加した（TH-12） |
| 検討事項 | 案は 3 つまでに絞る | この話し合いが終わった（D-8） |
`;

const WORKSPACE_RULE = `# ワークスペースルール

全てのワークスペースに適用する決まりを変える場合は、このファイルを直コミットで修正する。

## 開発ルール

| 区分 | ルール | 備考 |
| --- | --- | --- |
| サブエージェント | サブエージェントの結果を全て受け取ってから手番を返す | サブエージェントに MindStella を操作させない |

## 暫定ルール

| 区分 | ルール | 削除条件 |
| --- | --- | --- |

## 用語

| 区分 | 用語 | 説明 |
| --- | --- | --- |
| 入力 | セッションプロンプト | 起動・再開・圧縮の際に入力する文書 |
| 入力 | ターンプロンプト | コメント・案の選択が届くたびに入力する文書 |
`;

/** 原本の絶対パス */
const SOURCE_PATH = "/home/u/repo/mindstella/plugins/mindstella/content/workspace-rules.md";
/** ワークスペースの直下の CLAUDE.md の絶対パス（通常のファイルの場合） */
const FILE_PATH = "/home/u/ws/CLAUDE.md";
/** 切れ目の無い長いパス */
const LONG_PATH = `/home/u/${"very-long-folder-name-without-any-breaks-".repeat(8)}/plugins/mindstella/content/workspace-rules.md`;

/** 決まりを n 行持つ本文 */
const ruleWithRows = ({ title, count, rule }: { title: string; count: number; rule: string }) =>
  [`# ${title}`, "", "## 暫定ルール", "", "| 区分 | ルール | 削除条件 |", "| --- | --- | --- |", ...Array.from({ length: count }, (_, at) => `| 区分${String(at + 1)} | ${rule}${String(at + 1)} | TH-${String(at + 1)} |`), ""].join("\n");

const LONG_RULE = `資料に載せる図は左から右へ描き、${"凡例と注釈を図の下に置いて読み手が図だけで意味をたどれるようにする".repeat(3)}`;
const OVER_RULE = `docs/${"very-long-folder-name-without-any-breaks-".repeat(8)}rule.md の決まり`;

const comment = ({ id, target, body }: { id: string; target: string; body: string }) => ({ id, target, loc: null, thread: null, body, created: "2026-12-27T05:00:00+00:00" });
const RULE_COMMENTS = [
  comment({ id: "C-1", target: LOCAL_RULE_TARGET, body: "案の数の決まりは、もう削除してよい" }),
  comment({ id: "C-2", target: WORKSPACE_RULE_TARGET, body: "用語に「手番」も追加してほしい" }),
  comment({ id: "C-3", target: WORKSPACE_RULE_TARGET, body: "サブエージェントの決まりに、同時に動かす数も書いてほしい" }),
];

type WorkspaceReply = { content: string | null; path: string | null; state: "linked" | "missing" | "file" | "broken" };
const LINKED: WorkspaceReply = { content: WORKSPACE_RULE, path: SOURCE_PATH, state: "linked" };

type RespondOptions = { local?: string | null; workspace?: WorkspaceReply; comments?: object[]; edits?: object[] };

const respond = ({ local = LOCAL_RULE, workspace = LINKED, comments = RULE_COMMENTS, edits = [] }: RespondOptions = {}) => {
  useEditSessionStore.getState().setBlocked([]);
  worker.use(
    http.get("*/api/workspace-rule", () => HttpResponse.json({ content: null, path: null, rules: { local: { content: local, path: "/home/u/ws/CLAUDE.local.md" }, workspace } })),
    http.get("*/api/edits", () => HttpResponse.json({ items: edits, count: edits.length })),
    http.get("*/api/comments", () => HttpResponse.json({ items: comments, drafts: [] })),
  );
};

const LOCAL_PATH = "/?tab=decisions&rule=local";
const WORKSPACE_PATH = "/?tab=decisions&rule=workspace";

const meta = {
  title: "App/PreviewShell/RulePane",
  component: InStoryRouter,
  args: { path: LOCAL_PATH, screen: PreviewShell },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 開いた直後。ローカルルールを選び、「編集する」を出す */
export const Local: Story = { beforeEach: () => { respond(); } };

/** ワークスペースルールに切り替えた。原本の本文を出し、「編集する」は出さない */
export const Workspace: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "ワークスペースルール" }));
    await expect(await canvas.findByRole("heading", { name: "CLAUDE.md", level: 2 })).toBeInTheDocument();
    await expect(canvas.queryByRole("button", { name: "編集する" })).toBeNull();
  },
};

/** ワークスペースルールの「コメント」のタブ。向けたコメントのみを並べる */
export const WorkspaceComments: Story = {
  args: { path: WORKSPACE_PATH },
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    await userEvent.click(await within(canvasElement).findByRole("button", { name: "コメント（2 件）" }));
    await within(canvasElement).findByText("用語に「手番」も追加してほしい");
  },
};

/** ローカルルールを編集している。切り替えは出さない */
export const Editing: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await expect(await canvas.findByLabelText("ローカルルールの本文")).toHaveValue(LOCAL_RULE);
    await expect(canvas.queryByRole("group", { name: "表示するルール" })).toBeNull();
  },
};

/** 異常: 端末の設定に原本の場所が無く、CLAUDE.md が配置されていない */
export const WorkspaceMissing: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: null, path: null, state: "missing" }, comments: [] }); } };

/** 異常: CLAUDE.md が、利用者の記載した通常のファイル */
export const WorkspaceFile: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: "# 私のリポジトリ\n\nこのリポジトリの説明と、作業の決まり。\n", path: FILE_PATH, state: "file" }, comments: [] }); } };

/** 異常: リンクの向き先の原本が無い */
export const WorkspaceBroken: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: null, path: SOURCE_PATH, state: "broken" }, comments: [] }); } };

/** 異常: リンクの向き先の原本が無く、パスが長い */
export const WorkspaceBrokenLongPath: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: null, path: LONG_PATH, state: "broken" }, comments: [] }); } };

/** 長い: 切れ目の無い長い決まりを持つ */
export const LongText: Story = { beforeEach: () => { respond({ local: ruleWithRows({ title: "ローカルルール", count: 3, rule: LONG_RULE }) }); } };

/** 多い: 決まりを 40 行持つ */
export const Many: Story = { beforeEach: () => { respond({ local: ruleWithRows({ title: "ローカルルール", count: 40, rule: "決まり" }) }); } };

/** 上限を超える: ワークスペースルールが、長いパスの決まりを 120 行持つ */
export const OverLimit: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { ...LINKED, content: ruleWithRows({ title: "ワークスペースルール", count: 120, rule: OVER_RULE }) } }); } };

/** 空: CLAUDE.local.md が無い */
export const Empty: Story = { beforeEach: () => { respond({ local: null, comments: [] }); } };
