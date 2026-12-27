// プレビューの外枠のストーリー。表示の設定のパネルを開き、タブの並び順をトップバーのタブと並べて確認する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import type { Prefs } from "@/shared/stores/prefs-store";
import { PREFS_KEY } from "@/shared/stores/theme-store";
import { worker } from "@/testing/msw/browser";
import { CLAUDE_MD_FILES, claudeMdFilesOf, claudeMdHandlers } from "@/testing/msw/claude-md";
import { RECORDS } from "@/testing/msw/handlers";
import { InStoryRouter } from "@/testing/story-router";

const items = ({ prefix, count }: { prefix: string; count: number }) => Array.from({ length: count }, (_, at) => ({ id: `${prefix}-${String(at + 1)}`, title: `${prefix}-${String(at + 1)}の題`, status: "確認中" }));

/** 種類ごとに同じ件数の記録（資料は、作った資料と外部の資料を同じ件数ずつ） */
const recordsOf = (count: number) => ({
  ...RECORDS,
  decisions: items({ prefix: "D", count }).map((item) => ({ ...item, status: "未決定" })),
  tasks: items({ prefix: "T", count }).map((item) => ({ ...item, status: "未着手" })),
  research: items({ prefix: "R", count }),
  docs: [...items({ prefix: "A", count }), ...items({ prefix: "AX", count }).map((item) => ({ ...item, external: { source: "ext", ref: "develop", path: `docs/${item.id}.md` } }))],
  terms: items({ prefix: "G", count }).map((item) => ({ ...item, meaning: "意味" })),
  notes: items({ prefix: "N", count }),
  logs: items({ prefix: "L", count }).map((item) => ({ ...item, date: "2026-12-04" })),
  derived: { ready: [] },
});

/** 記録の件数と、端末の保存領域の表示の上書きを用意する */
const prepare = ({ count = 3, prefs = {}, files = CLAUDE_MD_FILES }: { count?: number; prefs?: Prefs; files?: readonly ClaudeMdFile[] }) => () => {
  localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  worker.use(http.get("*/api/records", () => HttpResponse.json(recordsOf(count))), ...claudeMdHandlers({ files }));
  return () => {
    localStorage.removeItem(PREFS_KEY);
  };
};

const meta = {
  title: "App/PreviewShell/DisplaySettingsPanel",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  beforeEach: prepare({}),
  args: { path: "/?panel=display", screen: PreviewShell },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 既定の並び。概要の後に検討事項・資料・外部・CLAUDE.md・タスク・調査・用語集・メモ・会話ログを並べる */
export const DefaultOrder: Story = {};

/** 会話ログのつまみで Home キーを押した。トップバーのタブも概要の次が会話ログになり、変えている項目に「タブの並び順」を出す */
export const Reordered: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const handle = await canvas.findByRole("button", { name: "会話ログの並び順を変更" });
    handle.focus();
    await userEvent.keyboard("{Home}");
    const bar = canvas.getByRole("navigation", { name: "項目の種類" });
    await expect(within(bar).getAllByRole("link")[1]).toHaveTextContent("会話ログ");
    await expect(canvas.getByText("タブの並び順")).toBeInTheDocument();
  },
};

/** 並び順を変えた後に、会話ログを表示しない。一覧の並びは残り、トップバーに会話ログのタブを出さない */
export const HiddenKindKeepsPlace: Story = { beforeEach: prepare({ prefs: { tabOrder: ["logs", "decisions", "docs", "external", "tasks", "research", "terms", "notes"], kinds: ["decisions", "tasks", "research", "docs", "terms", "notes"] } }) };

/** 端末に残した並び順にメモと会話ログが無い。末尾に既定の並びの順で出す */
export const MissingTabsLast: Story = { beforeEach: prepare({ prefs: { tabOrder: ["terms", "docs", "external", "decisions", "tasks", "research"] } }) };

/** この端末で変えている項目の名前を全て並べる */
export const LongText: Story = {
  beforeEach: prepare({
    prefs: {
      tabOrder: ["logs", "decisions", "docs", "external", "tasks", "research", "terms", "notes"],
      kinds: ["decisions", "tasks", "research", "docs", "notes", "logs"],
      columns: Object.fromEntries(["decisions", "tasks", "research", "docs", "terms", "notes", "logs"].map((kind) => [kind, { hidden: ["tags"], pinTo: null }])),
      minimap: false,
      sectionFold: false,
      reviewOrder: "oldest",
      focusAfterAdd: "none",
      singleKeyShortcuts: false,
      favoritesFirst: false,
      favoritesOnly: true,
    },
  }),
};

/** 種類ごとの件数が 3 桁。CLAUDE.md は 33 件 */
export const Many: Story = { beforeEach: prepare({ count: 100, files: claudeMdFilesOf({ count: 20, folder: "folder-", imports: 10 }) }) };

/** 種類ごとの件数が 4 桁。CLAUDE.md は 55 件 */
export const OverLimit: Story = { beforeEach: prepare({ count: 1200, files: claudeMdFilesOf({ count: 12, folder: "folder-", imports: 40 }) }) };

/** 記録が 1 件も無い */
export const Empty: Story = { beforeEach: prepare({ count: 0 }) };
