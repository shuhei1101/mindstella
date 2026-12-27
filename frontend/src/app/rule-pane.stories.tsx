// ルールのペインのストーリー。右のペインに、ローカルルール（CLAUDE.local.md）とワークスペースルール（CLAUDE.md。原本へのリンク）のうち URL の `rule` が指すものを出し、詳細パネルと同じ見出しで本文とコメントを切り替える。ルール・保存待ちの編集・レビュー中のコメントは MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, waitFor, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import type { RuleReply } from "@/shared/api/generated/model";
import { LOCAL_RULE_TARGET, WORKSPACE_RULE_TARGET, type BlockedEdit } from "@/shared/core/edits";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import breakpoints from "@/shared/styles/breakpoints.json";
import { worker } from "@/testing/msw/browser";
import { stallLibrary } from "@/testing/stalled-libraries";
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
/** ワークスペースの直下の CLAUDE.md の絶対パス */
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

/** 溜めた本文（決まりを 1 行加えた） */
const STAGED_RULE = `${LOCAL_RULE}| 返信 | 返信は 5 行までにする | 返信の長さを規約に追加した（TH-15） |\n`;

/** ローカルルールの保存待ちの編集 */
const LOCAL_RULE_EDIT = { id: "E-1", target: LOCAL_RULE_TARGET, op: "set", key: "body", value: STAGED_RULE, before: LOCAL_RULE, created: "2026-12-27T05:00:00+00:00" };

/** ペインの見出しに「全画面表示」のボタンを出す画面の幅。狭い幅では、ペインが最初から画面いっぱいに出る */
const FULL_BUTTON_QUERY = `(width >= ${breakpoints.lg})`;

/** 「全画面表示」のボタンを押し、全画面に替わったかを返却する。ボタンを出さない幅では、ボタンが無いことを確認する */
const openFullscreen = async (canvasElement: HTMLElement): Promise<boolean> => {
  const canvas = within(canvasElement);
  if (!window.matchMedia(FULL_BUTTON_QUERY).matches) {
    await expect(await canvas.findByRole("complementary", { name: "ルール" })).toBeInTheDocument();
    await expect(canvas.queryByRole("button", { name: "全画面表示" })).toBeNull();
    return false;
  }
  await userEvent.click(await canvas.findByRole("button", { name: "全画面表示" }));
  await expect(await within(document.body).findByRole("button", { name: "元の大きさに戻す" })).toBeInTheDocument();
  return true;
};

const LINKED: RuleReply = { content: WORKSPACE_RULE, path: FILE_PATH, state: "linked", link_to: SOURCE_PATH };

type RespondOptions = { local?: string | null; workspace?: RuleReply; comments?: object[]; edits?: object[]; blocked?: BlockedEdit[] };

const respond = ({ local = LOCAL_RULE, workspace = LINKED, comments = RULE_COMMENTS, edits = [], blocked = [] }: RespondOptions = {}) => {
  useEditSessionStore.getState().setBlocked(blocked);
  worker.use(
    http.get("*/api/rules/local", () => HttpResponse.json({ content: local, path: "/home/u/ws/CLAUDE.local.md", state: local === null ? "missing" : "file", link_to: null } satisfies RuleReply)),
    http.get("*/api/rules/workspace", () => HttpResponse.json(workspace)),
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

/** ローカルルールを開いた。「編集する」を出す */
export const Local: Story = { beforeEach: () => { respond(); } };

/** ワークスペースルールを開いた。原本の本文を出し、「編集する」は出さない */
export const Workspace: Story = {
  args: { path: WORKSPACE_PATH },
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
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

/** ローカルルールを編集している */
export const Editing: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await expect(await canvas.findByLabelText("ローカルルールの本文")).toHaveValue(LOCAL_RULE);
  },
};

/** 見出しの「全画面表示」を押した。ルールの中身を詳細の全画面と同じモーダルで大きく出す */
export const Fullscreen: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    await openFullscreen(canvasElement);
  },
};

/** ペインを閉じている。トップバーのルールのボタンを押すと、ローカルルールを開く */
export const Closed: Story = {
  args: { path: "/?tab=decisions" },
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "ローカルルール（CLAUDE.local.md）" }));
    await expect(await canvas.findByRole("complementary", { name: "ルール" })).toBeInTheDocument();
  },
};

/** 項目追加のパネルに替わった右のペインで、トップバーのルールのボタンを 1 回押すと、項目追加を閉じてローカルルールを開く */
export const FromAdding: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "検討事項の項目を追加" }));
    await expect(await canvas.findByRole("complementary", { name: "検討事項を追加" })).toBeInTheDocument();
    await expect(canvas.queryByRole("complementary", { name: "ルール" })).not.toBeInTheDocument();
    await userEvent.click(canvas.getByRole("button", { name: "ローカルルール（CLAUDE.local.md）" }));
    await expect(await canvas.findByRole("complementary", { name: "ルール" })).toBeInTheDocument();
    await expect(canvas.queryByRole("complementary", { name: "検討事項を追加" })).not.toBeInTheDocument();
  },
};

/** 編集中に入力してから「全画面表示」を押し、全画面でも入力が残る。「元の大きさに戻す」でペインへ戻っても入力は残り、フォーカスはペインの「全画面表示」のボタンへ戻る */
export const EditingFullscreen: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const page = within(document.body);
    const added = "| 返信 | 返信は 5 行までにする | - |";
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await userEvent.type(await canvas.findByLabelText("ローカルルールの本文"), added);
    if (!(await openFullscreen(canvasElement))) return;
    await expect(await page.findByLabelText("ローカルルールの本文")).toHaveValue(`${LOCAL_RULE}${added}`);
    await userEvent.click(page.getByRole("button", { name: "元の大きさに戻す" }));
    await expect(await canvas.findByLabelText("ローカルルールの本文")).toHaveValue(`${LOCAL_RULE}${added}`);
    await waitFor(async () => { await expect(canvas.getByRole("button", { name: "全画面表示" })).toHaveFocus(); });
  },
};

/** 編集を保存待ちに溜めた。溜めた本文を描き、ペインの見出しとトップバーのボタンに保存待ちのマーカーを出す */
export const Staged: Story = { beforeEach: () => { respond({ edits: [LOCAL_RULE_EDIT] }); } };

/** 異常: 溜めた後に CLAUDE.local.md が書き換わった。書き込めない理由と、編集を取り消すボタンを出す */
export const Blocked: Story = {
  beforeEach: () => {
    respond({ edits: [LOCAL_RULE_EDIT], blocked: [{ id: "E-1", reason: "changed", detail: "保存待ちに溜めた後に CLAUDE.local.md が書き換わったため、書き込めません。編集を取り消して、今の本文から編集してください。", refs: [] }] });
  },
};

/** 異常: ルールのファイルを読み込めない */
export const LoadFailed: Story = {
  beforeEach: () => {
    respond();
    worker.use(http.get("*/api/rules/local", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "CLAUDE.local.md を読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })));
  },
};

/** mdmark を待つ間（1 秒以上）。説明の下に、詳細パネルの本文と同じ読み込み中の表示を出す */
export const BodyLibraryLoading: Story = {
  beforeEach: () => {
    respond();
    return stallLibrary({ name: "mdmark", elapsed: 2000 });
  },
};

/** 異常: 端末の設定に原本の場所が無く、CLAUDE.md が配置されていない */
export const WorkspaceMissing: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: null, path: FILE_PATH, state: "missing", link_to: null }, comments: [] }); } };

/** 異常: CLAUDE.md が、利用者の記載した通常のファイル */
export const WorkspaceFile: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: "# 私のリポジトリ\n\nこのリポジトリの説明と、作業の決まり。\n", path: FILE_PATH, state: "file", link_to: null }, comments: [] }); } };

/** 異常: リンクの向き先の原本が無い */
export const WorkspaceBroken: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: null, path: FILE_PATH, state: "broken", link_to: SOURCE_PATH }, comments: [] }); } };

/** 異常: リンクの向き先の原本が無く、パスが長い */
export const WorkspaceBrokenLongPath: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { content: null, path: FILE_PATH, state: "broken", link_to: LONG_PATH }, comments: [] }); } };

/** 長い: 切れ目の無い長い決まりを持つ */
export const LongText: Story = { beforeEach: () => { respond({ local: ruleWithRows({ title: "ローカルルール", count: 3, rule: LONG_RULE }) }); } };

/** 多い: 決まりを 40 行持つ */
export const Many: Story = { beforeEach: () => { respond({ local: ruleWithRows({ title: "ローカルルール", count: 40, rule: "決まり" }) }); } };

/** 上限を超える: ワークスペースルールが、長いパスの決まりを 120 行持つ */
export const OverLimit: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ workspace: { ...LINKED, content: ruleWithRows({ title: "ワークスペースルール", count: 120, rule: OVER_RULE }) } }); } };

/** 空: CLAUDE.local.md が無い */
export const Empty: Story = { beforeEach: () => { respond({ local: null, comments: [] }); } };
