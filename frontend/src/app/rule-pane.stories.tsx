// 「CLAUDE.md」タブと右のペインを並べたストーリー。一覧で選んだファイルを右のペインに開き、詳細パネルと同じ見出しで本文とコメントを切り替える。本文・保存待ちの編集・書き込めない理由・レビュー中のコメントは MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, waitFor, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { LOCAL_RULE_TARGET, type BlockedEdit } from "@/shared/core/edits";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import breakpoints from "@/shared/styles/breakpoints.json";
import { worker } from "@/testing/msw/browser";
import { CLAUDE_MD_DETACHED, CLAUDE_MD_FILES, CLAUDE_MD_IMPORTS, CLAUDE_MD_LOCAL_BROKEN, CLAUDE_MD_MANAGED, CLAUDE_MD_MISSING, CLAUDE_MD_NOT_PLACED, CLAUDE_MD_OTHER_LINK, CLAUDE_MD_OUTSIDE_IMPORT, CLAUDE_MD_UNREADABLE, claudeMdBrokenLink, claudeMdFilesOf, claudeMdHandlers, claudeMdTargetOf, LOCAL_CLAUDE_MD } from "@/testing/msw/claude-md";
import { RECORDS } from "@/testing/msw/handlers";
import { stallLibrary } from "@/testing/stalled-libraries";
import { InStoryRouter } from "@/testing/story-router";

/** 決まりを n 行持つ本文 */
const bodyWithRows = ({ count, rule }: { count: number; rule: string }) =>
  ["# ローカルルール", "", "| 区分 | ルール | 削除条件 |", "| --- | --- | --- |", ...Array.from({ length: count }, (_, at) => `| 対象${String(at + 1)} | ${rule}${String(at + 1)} | S-${String(at + 1)} |`), ""].join("\n");

/** 上のフォルダの CLAUDE.md の本文 */
const VIDEO_CLAUDE_MD = "# 動画作成ルール\n\n| 区分 | ルール | 備考 |\n| --- | --- | --- |\n| 字幕 | 1 行は 20 文字までにする | - |\n";

/** 溜めた本文（決まりを 1 行置き換えた） */
const STAGED_RULE = LOCAL_CLAUDE_MD.replace("| 資料 | 出典の無い数字は資料に入れない | - |\n", "| 検討事項 | 案は 3 つまでに絞る | - |\n");

/** 長い・上限を超える場面の、切れ目の無い決まりの文 */
const LONG_RULE = `資料に載せる図は左から右へ描き、ノードの名前は記録の用語集のタイトルにそろえ、${"凡例と注釈を図の下に置いて読み手が図だけで意味をたどれるようにする".repeat(3)}`;
/** 長いフォルダの名前と、ファイル名の上限（255 バイト）に近いフォルダの名前 */
const LONG_FOLDER = "very-long-folder-name-without-any-breaks-";
const OVER_FOLDER = "very-long-folder-name-without-any-breaks-".repeat(6);
const OVER_PATH = `docs/${"very-long-folder-name-without-any-breaks-".repeat(8)}rule.md`;

/** CLAUDE.mdの保存待ちの編集 */
const LOCAL_RULE_EDIT = { id: "E-1", target: LOCAL_RULE_TARGET, op: "set", key: "body", value: STAGED_RULE, before: LOCAL_CLAUDE_MD, created: "2026-12-04T05:00:00+00:00" };

/** CLAUDE.mdへ向けたレビュー中のコメント（全体へのコメントと、選んだ箇所へのコメント） */
const RULE_COMMENTS = [
  { id: "C-1", target: LOCAL_RULE_TARGET, loc: null, thread: null, body: "表に、AI が追記した日付の列も追加してほしい", created: "2026-12-06T05:00:00+00:00" },
  { id: "C-2", target: LOCAL_RULE_TARGET, loc: { kind: "body", quote: "出典の無い数字は資料に入れない", prefix: "| 資料 | ", suffix: " | - |" }, thread: null, body: "出典の書き方（URL か記録の ID か）も決まりに書いておきたい", created: "2026-12-06T05:02:00+00:00" },
];

/** ペインの見出しに「全画面表示」のボタンを出す画面の幅。狭い幅では、ペインが最初から画面いっぱいに出る */
const FULL_BUTTON_QUERY = `(width >= ${breakpoints.lg})`;

/** 「全画面表示」のボタンを押し、全画面に替わったかを返却する。ボタンを出さない幅では、ボタンが無いことを確認する */
const openFullscreen = async (canvasElement: HTMLElement): Promise<boolean> => {
  const canvas = within(canvasElement);
  if (!window.matchMedia(FULL_BUTTON_QUERY).matches) {
    await expect(await canvas.findByRole("complementary", { name: "CLAUDE.md のペイン" })).toBeInTheDocument();
    await expect(canvas.queryByRole("button", { name: "全画面表示" })).toBeNull();
    return false;
  }
  await userEvent.click(await canvas.findByRole("button", { name: "全画面表示" }));
  await expect(await within(document.body).findByRole("button", { name: "元の大きさに戻す" })).toBeInTheDocument();
  return true;
};

type RespondOptions = { content?: string; files?: readonly ClaudeMdFile[]; /** CLAUDE.local.md のほかのファイルの本文 */ others?: Record<string, string>; edits?: object[]; blocked?: BlockedEdit[]; comments?: object[]; threads?: object[] };

const respond = ({ content = LOCAL_CLAUDE_MD, files = CLAUDE_MD_FILES, others = {}, edits = [], blocked = [], comments = [], threads = [] }: RespondOptions = {}) => {
  useEditSessionStore.getState().setBlocked(blocked);
  worker.use(
    ...claudeMdHandlers({ files, contents: { ...others, local: content } }),
    http.get("*/api/edits", () => HttpResponse.json({ items: edits, count: edits.length })),
    http.get("*/api/comments", () => HttpResponse.json({ items: comments, drafts: [] })),
    http.get("*/api/threads", () => HttpResponse.json({ threads })),
  );
};

/** 切れ目の無い長いパスの決まりを 120 行持つ本文と、上限に近い長さのパスを持つ一覧 */
const respondOverLimit = () => { respond({ content: bodyWithRows({ count: 120, rule: `${OVER_PATH} の決まり` }), files: claudeMdFilesOf({ count: 12, folder: OVER_FOLDER, imports: 40 }) }); };

const meta = {
  title: "App/PreviewShell/RulePane",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  args: { path: "/?tab=claude-md&rule=local", screen: PreviewShell },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 一覧で CLAUDE.local.md を選んだ。選んだ行を選択中の見た目にする。ペインの見出しは詳細パネルと同じ並び（タイトル・本文とコメントの切り替え・編集する・← →・全画面表示・閉じる）で、本文のタブに CLAUDE.md の本文を描く */
export const Shown: Story = { beforeEach: () => { respond({ comments: RULE_COMMENTS }); } };

/** 見出しのコメントのボタンを押した。CLAUDE.mdへのレビュー中のコメントを並べ、下にCLAUDE.mdへのコメントの入力を出す */
export const Comments: Story = {
  beforeEach: () => { respond({ comments: RULE_COMMENTS }); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "コメント（2 件）" }));
    // 本文は描画ライブラリの読み込みの後に描き直すため、取得した要素は後から参照しない
    await canvas.findByText("表に、AI が追記した日付の列も追加してほしい");
  },
};

/** 見出しの「全画面表示」を押した。CLAUDE.mdの中身を詳細の全画面と同じモーダルで大きく出し、見出しは「元の大きさに戻す」になる */
export const Fullscreen: Story = {
  beforeEach: () => { respond({ comments: RULE_COMMENTS }); },
  play: async ({ canvasElement }) => {
    await openFullscreen(canvasElement);
  },
};

/** 見出しの「編集する」を押した（詳細パネルの「編集する」と同じ位置）。CLAUDE.md の本文を Markdown のまま入力欄に出す */
export const Editing: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await expect(await canvas.findByLabelText("CLAUDE.local.md の本文")).toHaveValue(LOCAL_CLAUDE_MD);
  },
};

/** 編集中に入力してから「全画面表示」を押し、全画面でも入力が残る。「元の大きさに戻す」でペインへ戻っても入力は残り、フォーカスはペインの「全画面表示」のボタンへ戻る */
export const EditingFullscreen: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const page = within(document.body);
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await userEvent.type(await canvas.findByLabelText("CLAUDE.local.md の本文"), "| 資料 | 図は左から右へ描く | S-3 |");
    if (!(await openFullscreen(canvasElement))) return;
    await expect(await page.findByLabelText("CLAUDE.local.md の本文")).toHaveValue(`${LOCAL_CLAUDE_MD}| 資料 | 図は左から右へ描く | S-3 |`);
    await userEvent.click(page.getByRole("button", { name: "元の大きさに戻す" }));
    await expect(await canvas.findByLabelText("CLAUDE.local.md の本文")).toHaveValue(`${LOCAL_CLAUDE_MD}| 資料 | 図は左から右へ描く | S-3 |`);
    await waitFor(async () => { await expect(canvas.getByRole("button", { name: "全画面表示" })).toHaveFocus(); });
  },
};

/** 編集を保存待ちに溜めた。溜めた本文を描き、ペインの見出しとトップバーの「CLAUDE.md」タブに保存待ちのマーカーを出す */
export const Staged: Story = { beforeEach: () => { respond({ edits: [LOCAL_RULE_EDIT] }); } };

/** 異常: 溜めた後に CLAUDE.local.md が書き換わった。書き込めない理由と、編集を取り消すボタンを出す */
export const Blocked: Story = {
  beforeEach: () => {
    respond({ content: `${LOCAL_CLAUDE_MD}| 検討事項 | 案は 3 つまでに絞る | S-2 |\n`, edits: [LOCAL_RULE_EDIT], blocked: [{ id: "E-1", reason: "changed", detail: "保存待ちに溜めた後に CLAUDE.local.md が書き換わったため、書き込めません。編集を取り消して、今の本文から編集してください。", refs: [] }] });
  },
};

/** 異常: CLAUDE.md を読み込めない。読み込めない旨を出す */
export const LoadFailed: Story = {
  beforeEach: () => {
    respond();
    worker.use(http.get("*/api/claude-md/:id", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "CLAUDE.md を読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })));
  },
};

/** mdmark を待つ間（1 秒以上）。説明の下に、詳細パネルの本文と同じ読み込み中の表示を出す */
export const BodyLibraryLoading: Story = {
  beforeEach: () => {
    respond();
    return stallLibrary({ name: "mdmark", elapsed: 2000 });
  },
};

/** 一覧だけを表示している。1 件を選ぶと右のペインに開き、閉じると選んだ行へフォーカスを戻す */
export const Closed: Story = {
  args: { path: "/?tab=claude-md" },
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const row = await canvas.findByRole("button", { name: /video_creation\/CLAUDE\.md/ });
    await userEvent.click(row);
    await userEvent.click(await canvas.findByRole("button", { name: "CLAUDE.md を閉じる" }));
    await waitFor(async () => { await expect(row).toHaveFocus(); });
  },
};

/** 一覧で上のフォルダの CLAUDE.md を選んだ。「編集する」を出し、変更がほかのワークスペースにも適用されることと、Git にコミットされないことを本文の上に出す */
export const SharedFile: Story = {
  args: { path: "/?tab=claude-md&rule=video" },
  beforeEach: () => { respond(); },
};

/** 上のフォルダの CLAUDE.md で「編集する」を押した */
export const EditingSharedFile: Story = {
  args: { path: "/?tab=claude-md&rule=video" },
  beforeEach: () => { respond({ others: { video: VIDEO_CLAUDE_MD } }); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "編集する" }));
    await expect(await canvas.findByLabelText("CLAUDE.md の本文")).toHaveValue(VIDEO_CLAUDE_MD);
  },
};

/** 書き込む権限の無いファイルを選んだ。「編集する」を出さず、編集できない理由を本文の上に出す。コメントは入力できる */
export const ReadOnlyFile: Story = {
  args: { path: "/?tab=claude-md&rule=managed" },
  beforeEach: () => { respond({ files: CLAUDE_MD_MANAGED }); },
};

/** 一覧で、CLAUDE.local.md が取り込んだファイルを選んだ */
export const ImportedFile: Story = {
  args: { path: "/?tab=claude-md&rule=import-b" },
  beforeEach: () => { respond({ files: CLAUDE_MD_IMPORTS }); },
};

/** 一覧で、CLAUDE.local.md が取り込んだワークスペースの外のファイルを選んだ。適用範囲はワークスペースでも、変更がほかのワークスペースにも適用されることを本文の上に出す */
export const OutsideImportedFile: Story = {
  args: { path: "/?tab=claude-md&rule=import-outside" },
  beforeEach: () => { respond({ files: CLAUDE_MD_OUTSIDE_IMPORT }); },
};

/** 異常: 参照できないファイルを選んだ。本文の代わりに理由を出す */
export const UnreadableFile: Story = {
  args: { path: "/?tab=claude-md&rule=production" },
  beforeEach: () => { respond({ files: CLAUDE_MD_UNREADABLE }); },
};

const WORKSPACE_PATH = "/?tab=claude-md&rule=workspace";

/** ワークスペースの直下の CLAUDE.md（ワークスペースルール）を選んだ。全てのワークスペースに適用する決まりであることを本文の上に出し、「編集する」も出す */
export const Workspace: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond(); } };

/** 異常: 直下の CLAUDE.md が配置されていない。一覧に「未作成」の行、ペインに設定の方法を出し、「編集する」は出さない */
export const WorkspaceMissing: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ files: CLAUDE_MD_NOT_PLACED }); } };

/** 異常: 直下の CLAUDE.md が、利用者の記載した通常のファイル。共通の決まりが適用されないことを本文の上に出す */
export const WorkspaceFile: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ files: CLAUDE_MD_DETACHED, others: { workspace: "# 私のリポジトリ\n\nこのリポジトリの説明と、作業の決まり。\n" } }); } };

/** 異常: 直下の CLAUDE.md が、原本ではないファイルを指すリンク。共通の決まりが適用されないことと、変更がほかのワークスペースにも適用されることを出す */
export const WorkspaceOtherLink: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ files: CLAUDE_MD_OTHER_LINK }); } };

/** 異常: 直下の CLAUDE.md のリンク先が無い。リンク先のパスと理由を出す */
export const WorkspaceBroken: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ files: claudeMdBrokenLink() }); } };

/** 異常: 直下の CLAUDE.md のリンク先が無く、パスが長い */
export const WorkspaceBrokenLongPath: Story = { args: { path: WORKSPACE_PATH }, beforeEach: () => { respond({ files: claudeMdBrokenLink(`/home/u/${OVER_PATH}`) }); } };

/** 異常: 編集を保存待ちに溜めた後に、CLAUDE.local.md のリンク先が無くなった。理由の下に、溜めた本文を出す */
export const LocalBrokenStaged: Story = { beforeEach: () => { respond({ files: CLAUDE_MD_LOCAL_BROKEN, edits: [LOCAL_RULE_EDIT] }); } };

/** 異常: 一覧に無いファイルを指す URL を開いた。一覧は出し、ペインにファイルが見つからないことを出す */
export const NotListedFile: Story = {
  args: { path: "/?tab=claude-md&rule=deleted" },
  beforeEach: () => { respond(); },
};

/** 差分の点と保存待ちのマーカーをタブの帯に同時に出す。形と位置で見分ける */
export const StagedWithDiff: Story = {
  args: { path: "/?tab=claude-md&rule=local&diff=pending" },
  beforeEach: () => {
    respond({ edits: [LOCAL_RULE_EDIT] });
    worker.use(http.get("*/api/records", () => HttpResponse.json({ ...RECORDS, changes: { ...RECORDS.changes, pending: { added: ["D-1"], changed: ["T-1"] } } })));
  },
};

/** コメントの一覧から、上のフォルダの CLAUDE.md へ向けたレビュー中のコメントを開く。向け先に、同じ名前のファイルを見分ける直上のフォルダを出す */
export const FromReview: Story = {
  args: { path: "/?tab=decisions&panel=comments&review=1" },
  beforeEach: () => {
    respond({ comments: [{ id: "C-3", target: claudeMdTargetOf({ id: "video" }), loc: null, thread: null, body: "字幕の長さの決まりも追加してほしい", created: "2026-12-06T05:00:00+00:00" }, ...RULE_COMMENTS] });
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: /^CLAUDE\.md ?video_creation/ }));
    await expect(await canvas.findByRole("complementary", { name: "CLAUDE.md のペイン" })).toBeInTheDocument();
  },
};

/** 長いパス: 切れ目の無い長い決まりを持つ */
export const LongText: Story = { beforeEach: () => { respond({ content: bodyWithRows({ count: 3, rule: LONG_RULE }), files: claudeMdFilesOf({ count: 3, folder: LONG_FOLDER }) }); } };

/** 多い: 決まりを 40 行持つ */
export const Many: Story = { beforeEach: () => { respond({ content: bodyWithRows({ count: 40, rule: "決まり" }), files: claudeMdFilesOf({ count: 20, folder: "folder-", imports: 10 }) }); } };

/** 上限を超える: 切れ目の無い長いパスの決まりを 120 行持つ */
export const OverLimit: Story = { beforeEach: respondOverLimit };

/** 空: CLAUDE.local.md がまだ無い。一覧に「未作成」の行、ペインに空の表示を出し、見出しの「編集する」から記載できる */
export const Empty: Story = { beforeEach: () => { respond({ files: CLAUDE_MD_MISSING }); } };

/** 直上のフォルダの名前が上限（255 バイト）に近いファイルを含む一覧と、そのファイルの向け先 */
const OVER_LIMIT_FILES = claudeMdFilesOf({ count: 1, folder: OVER_FOLDER });
const LONG_TARGET = claudeMdTargetOf({ id: "ancestor-1", files: OVER_LIMIT_FILES });

/** 直上のフォルダの名前が上限に近い CLAUDE.md へ向けたスレッド */
const LONG_TARGET_THREAD = { id: "TH-1", status: "open", summary: "字幕の長さの決まりの相談", tags: [], target: LONG_TARGET, target_title: null, loc: null, posts: [{ id: "P-1", author: "user", body: "字幕の長さの決まりも追加してほしい", created: "2026-12-06T05:00:00+00:00", seen: true }], events: [], keep: null };

/** 上限を超える: レビュー中の書き込みの向け先。直上のフォルダの名前を 1 行で省略し、全文をツールチップに出す */
export const ReviewTargetOverLimit: Story = {
  args: { path: "/?tab=claude-md&panel=comments&review=1" },
  beforeEach: () => { respond({ files: OVER_LIMIT_FILES, comments: [{ id: "C-3", target: LONG_TARGET, loc: null, thread: null, body: "字幕の長さの決まりも追加してほしい", created: "2026-12-06T05:00:00+00:00" }] }); },
};

/** 上限を超える: スレッドの一覧の行の向け先 */
export const ThreadListTargetOverLimit: Story = {
  args: { path: "/?tab=claude-md&panel=comments" },
  beforeEach: () => { respond({ files: OVER_LIMIT_FILES, threads: [LONG_TARGET_THREAD, { ...LONG_TARGET_THREAD, id: "TH-2", target: claudeMdTargetOf({ id: "user", files: OVER_LIMIT_FILES }) }, { ...LONG_TARGET_THREAD, id: "TH-3", target: LOCAL_RULE_TARGET }] }); },
};

/** 上限を超える: スレッドの画面の向け先 */
export const ThreadTargetOverLimit: Story = {
  args: { path: "/?tab=claude-md&panel=comments&thread=TH-1" },
  beforeEach: () => { respond({ files: OVER_LIMIT_FILES, threads: [LONG_TARGET_THREAD] }); },
};

/** 上限を超える: 本文の入力欄 */
export const EditingOverLimit: Story = {
  beforeEach: respondOverLimit,
  play: async ({ canvasElement }) => {
    await userEvent.click(await within(canvasElement).findByRole("button", { name: "編集する" }));
    await expect(await within(canvasElement).findByLabelText("CLAUDE.local.md の本文")).toBeInTheDocument();
  },
};

/** 上限を超える: 全画面の本文 */
export const FullscreenOverLimit: Story = {
  beforeEach: respondOverLimit,
  play: async ({ canvasElement }) => {
    await openFullscreen(canvasElement);
  },
};

/** 上のフォルダの CLAUDE.md の「コメント」のタブ。どのファイルへのコメントかを、適用範囲とパスで示す */
export const SharedFileComments: Story = {
  args: { path: "/?tab=claude-md&rule=video" },
  beforeEach: () => { respond({ comments: [{ id: "C-3", target: claudeMdTargetOf({ id: "video" }), loc: null, thread: null, body: "字幕の長さの決まりも追加してほしい", created: "2026-12-06T05:00:00+00:00" }] }); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "コメント（1 件）" }));
    await canvas.findByText("字幕の長さの決まりも追加してほしい");
  },
};
