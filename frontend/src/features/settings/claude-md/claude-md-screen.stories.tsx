// 「CLAUDE.md」タブの画面のストーリー。適用されるファイルの一覧と、参照できない・未作成・読み込みに失敗した状態を MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { delay, http, HttpResponse } from "msw";
import { expect, fn, userEvent, within } from "storybook/test";

import { ClaudeMdScreen } from "@/features/settings/claude-md/claude-md-screen";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { LOCAL_RULE_TARGET } from "@/shared/core/edits";
import { worker } from "@/testing/msw/browser";
import { CLAUDE_MD_EMPTY, CLAUDE_MD_FILES, CLAUDE_MD_IMPORTS, CLAUDE_MD_MISSING, CLAUDE_MD_UNREADABLE, claudeMdFilesOf, claudeMdHandlers, LOCAL_CLAUDE_MD } from "@/testing/msw/claude-md";

const respond = (files: readonly ClaudeMdFile[]) => () => { worker.use(...claudeMdHandlers({ files })); };

/** 切れ目の無い長いフォルダの名前と、ファイル名の上限（255 バイト）に近い名前 */
const LONG_FOLDER = "very-long-folder-name-without-any-breaks-";
const OVER_FOLDER = LONG_FOLDER.repeat(6);

const meta = {
  title: "Features/Settings/ClaudeMdScreen",
  component: ClaudeMdScreen,
  parameters: { layout: "fullscreen" },
  args: { selectedId: null, onOpen: fn() },
  // 画面の中と同じ見出しの順にするため、画面の見出し（h1）の下に配置する
  decorators: [
    (Story) => (
      <main>
        <h1>CLAUDE.md</h1>
        <Story />
      </main>
    ),
  ],
} satisfies Meta<typeof ClaudeMdScreen>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 動画作成のワークスペース。適用範囲ごとの見出しで区切り、作業フォルダに近いものから 6 件を並べる。シンボリックリンクの行には実体のパスも出す */
export const Default: Story = { beforeEach: respond(CLAUDE_MD_FILES) };

/** 1 件を選んでいる。選んだ行をマーカーの色の薄い面と枠で示す */
export const Selected: Story = { args: { selectedId: "video" }, beforeEach: respond(CLAUDE_MD_FILES) };

/** `@` で取り込んだファイルを、取り込み元の下に字下げして並べる */
export const Imports: Story = { beforeEach: respond(CLAUDE_MD_IMPORTS) };

/** CLAUDE.local.md がまだ無い。「未作成」の行を出し、押すと選べる */
export const Missing: Story = {
  beforeEach: respond(CLAUDE_MD_MISSING),
  play: async ({ canvasElement, args }) => {
    await userEvent.click(await within(canvasElement).findByRole("button", { name: /未作成/ }));
    await expect(args.onOpen).toHaveBeenCalledWith("local");
  },
};

/** 異常: 参照できないファイルがある。行を残し、理由を出す。ほかのファイルは通常どおり並べる */
export const Unreadable: Story = { beforeEach: respond(CLAUDE_MD_UNREADABLE) };

/** CLAUDE.local.md に保存待ちの編集がある */
export const Pending: Story = {
  beforeEach: () => {
    respond(CLAUDE_MD_FILES)();
    worker.use(http.get("*/api/edits", () => HttpResponse.json({ items: [{ id: "E-1", target: LOCAL_RULE_TARGET, op: "set", key: "body", value: "# ローカルルール\n", before: LOCAL_CLAUDE_MD, created: "2026-12-04T05:00:00+00:00" }], count: 1 })));
  },
};

/** 一覧の応答を待つ間（1 秒以上） */
export const Loading: Story = { beforeEach: () => { worker.use(http.get("*/api/claude-md", async () => { await delay("infinite"); return HttpResponse.json({ files: [] }); })); } };

/** 異常: 一覧を読み込めない。適用されるファイルが無い場合と区別できる文言と、再試行のボタンを出す */
export const LoadFailed: Story = {
  beforeEach: () => { worker.use(http.get("*/api/claude-md", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "CLAUDE.md を検索できません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } }))); },
  play: async ({ canvasElement }) => {
    await expect(await within(canvasElement).findByRole("button", { name: "再試行" })).toBeInTheDocument();
  },
};

/** 長い: 切れ目の無い長いフォルダの名前が続くパス。端末の管理者の CLAUDE.md も並べる */
export const LongText: Story = { beforeEach: respond(claudeMdFilesOf({ count: 3, folder: LONG_FOLDER })) };

/** 多い: 上のフォルダ 20 件と、4 階層まで続く取り込み 10 件 */
export const Many: Story = { beforeEach: respond(claudeMdFilesOf({ count: 20, folder: "folder-", imports: 10 })) };

/** 上限を超える: パスの長さの上限（4096 バイト）に近い上のフォルダ 12 件と、取り込み 40 件 */
export const OverLimit: Story = { beforeEach: respond(claudeMdFilesOf({ count: 12, folder: OVER_FOLDER, imports: 40 })) };

/** 空: 適用されるファイルが無い。「未作成」の CLAUDE.local.md の行だけを出す */
export const Empty: Story = { beforeEach: respond(CLAUDE_MD_EMPTY) };
