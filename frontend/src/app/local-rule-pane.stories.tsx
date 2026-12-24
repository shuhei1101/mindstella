// ローカルルールのペインのストーリー。トップバーのボタンで右のペインに CLAUDE.md を開き、詳細パネルと同じ見出しで本文とコメントを切り替える。本文・保存待ちの編集・書き込めない理由・レビュー中のコメントは MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, waitFor, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import { LOCAL_RULE_TARGET, type BlockedEdit } from "@/shared/core/edits";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import breakpoints from "@/shared/styles/breakpoints.json";
import { worker } from "@/testing/msw/browser";
import { LOCAL_RULE } from "@/testing/msw/handlers";
import { stallLibrary } from "@/testing/stalled-libraries";
import { InStoryRouter } from "@/testing/story-router";

/** 決まりを n 行持つローカルルールの本文 */
const localRuleWithRows = ({ count, rule }: { count: number; rule: string }) =>
  ["# ローカルルール", "", "| 対象 | 決まり | 出典 |", "| --- | --- | --- |", ...Array.from({ length: count }, (_, at) => `| 対象${String(at + 1)} | ${rule}${String(at + 1)} | S-${String(at + 1)} |`), ""].join("\n");

/** 溜めた本文（決まりを 1 行置き換えた） */
const STAGED_RULE = LOCAL_RULE.replace("| 資料 | 出典の無い数字は資料に入れない | D-1 |\n", "| 検討事項 | 案は 3 つまでに絞る | S-2 |\n");

/** 長い・上限を超える場面の、切れ目の無い決まりの文 */
const LONG_RULE = `資料に載せる図は左から右へ描き、ノードの名前は記録の用語集のタイトルにそろえ、${"凡例と注釈を図の下に置いて読み手が図だけで意味をたどれるようにする".repeat(3)}`;
const OVER_PATH = `docs/${"very-long-folder-name-without-any-breaks-".repeat(8)}rule.md`;

/** ローカルルールの保存待ちの編集 */
const LOCAL_RULE_EDIT = { id: "E-1", target: LOCAL_RULE_TARGET, op: "set", key: "body", value: STAGED_RULE, before: LOCAL_RULE, created: "2026-12-04T05:00:00+00:00" };

/** ローカルルールへ向けたレビュー中のコメント（全体へのコメントと、選んだ箇所へのコメント） */
const RULE_COMMENTS = [
  { id: "C-1", target: LOCAL_RULE_TARGET, loc: null, thread: null, body: "決まりの表に、AI が追記した日付の列も足してほしい", created: "2026-12-06T05:00:00+00:00" },
  { id: "C-2", target: LOCAL_RULE_TARGET, loc: { kind: "body", quote: "出典の無い数字は資料に入れない", prefix: "| 資料 | ", suffix: " | D-1 |" }, thread: null, body: "出典の書き方（URL か記録の ID か）も決まりに書いておきたい", created: "2026-12-06T05:02:00+00:00" },
];

/** ペインの見出しに「全画面表示」のボタンを出す画面の幅。狭い幅では、ペインが最初から画面いっぱいに出る */
const FULL_BUTTON_QUERY = `(width >= ${breakpoints.lg})`;

/** 「全画面表示」のボタンを押し、全画面に替わったかを返却する。ボタンを出さない幅では、ボタンが無いことを確認する */
const openFullscreen = async (canvasElement: HTMLElement): Promise<boolean> => {
  const canvas = within(canvasElement);
  if (!window.matchMedia(FULL_BUTTON_QUERY).matches) {
    await expect(await canvas.findByRole("complementary", { name: "ローカルルール" })).toBeInTheDocument();
    await expect(canvas.queryByRole("button", { name: "全画面表示" })).toBeNull();
    return false;
  }
  await userEvent.click(await canvas.findByRole("button", { name: "全画面表示" }));
  await expect(await within(document.body).findByRole("button", { name: "元の大きさに戻す" })).toBeInTheDocument();
  return true;
};

type RespondOptions = { content?: string | null; edits?: object[]; blocked?: BlockedEdit[]; comments?: object[] };

const respond = ({ content = LOCAL_RULE, edits = [], blocked = [], comments = [] }: RespondOptions = {}) => {
  useEditSessionStore.getState().setBlocked(blocked);
  worker.use(
    http.get("*/api/local-rule", () => HttpResponse.json({ content })),
    http.get("*/api/edits", () => HttpResponse.json({ items: edits, count: edits.length })),
    http.get("*/api/comments", () => HttpResponse.json({ items: comments, drafts: [] })),
  );
};

const meta = {
  title: "App/PreviewShell/LocalRulePane",
  component: InStoryRouter,
  args: { path: "/?tab=decisions&rule=1", screen: PreviewShell },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** トップバーの「ローカルルール」のボタンで開いた。見出しは詳細パネルと同じ並び（タイトル・本文とコメントの切り替え・編集する・← →・全画面表示・閉じる）で、本文のタブに CLAUDE.md の本文を描く */
export const Shown: Story = { beforeEach: () => { respond({ comments: RULE_COMMENTS }); } };

/** 見出しのコメントのボタンを押した。ローカルルールへのレビュー中のコメントを並べ、下にローカルルールへのコメントの入力を出す */
export const Comments: Story = {
  beforeEach: () => { respond({ comments: RULE_COMMENTS }); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "コメント（2 件）" }));
    // 本文は描画ライブラリの読み込みの後に描き直すため、取得した要素は後から参照しない
    await canvas.findByText("決まりの表に、AI が追記した日付の列も足してほしい");
  },
};

/** 見出しの「全画面表示」を押した。ローカルルールの中身を詳細の全画面と同じモーダルで大きく出し、見出しは「元の大きさに戻す」になる */
export const Fullscreen: Story = {
  beforeEach: () => { respond({ comments: RULE_COMMENTS }); },
  play: async ({ canvasElement }) => {
    await openFullscreen(canvasElement);
  },
};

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

/** 見出しの「編集する」を押した（詳細パネルの「編集する」と同じ位置）。CLAUDE.md の本文を Markdown のまま入力欄に出す */
export const Editing: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await expect(await canvas.findByLabelText("ローカルルールの本文")).toHaveValue(LOCAL_RULE);
  },
};

/** 編集中に入力してから「全画面表示」を押し、全画面でも入力が残る。「元の大きさに戻す」でペインへ戻っても入力は残り、フォーカスはペインの「全画面表示」のボタンへ戻る */
export const EditingFullscreen: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const page = within(document.body);
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await userEvent.type(await canvas.findByLabelText("ローカルルールの本文"), "| 資料 | 図は左から右へ描く | S-3 |");
    if (!(await openFullscreen(canvasElement))) return;
    await expect(await page.findByLabelText("ローカルルールの本文")).toHaveValue(`${LOCAL_RULE}| 資料 | 図は左から右へ描く | S-3 |`);
    await userEvent.click(page.getByRole("button", { name: "元の大きさに戻す" }));
    await expect(await canvas.findByLabelText("ローカルルールの本文")).toHaveValue(`${LOCAL_RULE}| 資料 | 図は左から右へ描く | S-3 |`);
    await waitFor(async () => { await expect(canvas.getByRole("button", { name: "全画面表示" })).toHaveFocus(); });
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

/** mdmark を待つ間（1 秒以上）。説明の下に、詳細パネルの本文と同じ読み込み中の表示を出す */
export const BodyLibraryLoading: Story = {
  beforeEach: () => {
    respond();
    return stallLibrary({ name: "mdmark", elapsed: 2000 });
  },
};

/** 長い: 切れ目の無い長い決まりを持つ */
export const LongText: Story = { beforeEach: () => { respond({ content: localRuleWithRows({ count: 3, rule: LONG_RULE }) }); } };

/** 多い: 決まりを 40 行持つ */
export const Many: Story = { beforeEach: () => { respond({ content: localRuleWithRows({ count: 40, rule: "決まり" }) }); } };

/** 上限を超える: 切れ目の無い長いパスの決まりを 120 行持つ */
export const OverLimit: Story = { beforeEach: () => { respond({ content: localRuleWithRows({ count: 120, rule: `${OVER_PATH} の決まり` }) }); } };

/** 空: CLAUDE.md が無い。空の表示を出し、見出しの「編集する」から記載できる */
export const Empty: Story = { beforeEach: () => { respond({ content: null }); } };
