// 資料の画面のストーリー。お気に入りの星・先頭への並び・お気に入りだけの表示・外部の資料と、データの量の場面を並べる
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { DocsScreen } from "@/features/docs/docs/docs-screen";
import { worker } from "@/testing/msw/browser";
import { RECORDS } from "@/testing/msw/handlers";
import { InStoryRouter } from "@/testing/story-router";
import { PREFS_KEY } from "@/shared/stores/theme-store";

const Screen = () => <DocsScreen drawerOpen={false} onCloseDrawer={() => undefined} />;

/** 画面の外枠と同じく窓の高さに収めた画面。ページの切り替えが下端に留まる場面に使用する */
const FramedScreen = () => (
  <div style={{ display: "flex", flexDirection: "column", height: "100dvh" }}>
    <Screen />
  </div>
);

/** 「外部」タブの画面（外部の資料のみを並べる） */
const ExternalScreen = () => <DocsScreen drawerOpen={false} onCloseDrawer={() => undefined} scope="external" />;

/** 作成日時を i 日ずつずらした資料 */
const doc = ({ n, title, status = "確認中" }: { n: number; title: string; status?: string }) => {
  const day = String((n % 28) + 1).padStart(2, "0");
  return { id: `A-${String(n)}`, title, status, kind: "比較", tags: [{ name: "画面" }], created: `2026-11-${day}T00:00:00+00:00`, updated: `2026-11-${day}T00:00:00+00:00`, body: "## 比較\n\n本文" };
};

const DOCS = [doc({ n: 1, title: "画面の配色の比較" }), doc({ n: 2, title: "一覧の並べ替えの調査" }), doc({ n: 3, title: "お気に入りの置き場所の比較", status: "完成" })];

const LONG_DOCS = [
  doc({ n: 1, title: "カードの一覧とボードと表のそれぞれで、お気に入りに登録した資料をどの位置に並べるかと、表示の設定で切り替えたときの見え方を比べた長いタイトルの資料" }),
  doc({ n: 2, title: "長い英字を含む資料 FavoriteToggleAriaPressedStateAndKeyboardOperationNotes" }),
  doc({ n: 3, title: "短い資料" }),
];

const MANY_DOCS = Array.from({ length: 40 }, (_, index) => doc({ n: index + 1, title: `資料 ${String(index + 1)} の比較`, status: index % 3 === 0 ? "完成" : "確認中" }));

/** ページに分かれる件数の資料。3 件に 1 件が完成 */
const pagedDocs = (count: number) => Array.from({ length: count }, (_, index) => doc({ n: index + 1, title: `資料 ${String(index + 1)} の比較`, status: index % 3 === 0 ? "完成" : "確認中" }));

/** 60 番目と 230 番目の資料を変えたまとまり */
const PAGED_CHANGES = { ...RECORDS.changes, last_seq: 1, sets: [{ id: "V-1", at: "2026-12-26T00:00:00+00:00", summary: "資料を修正", until_seq: 1, added: [], changed: ["A-60", "A-230"], removed: [] }] };

/** ほかの配信元のブランチの文書を登録した外部の資料 */
const externalDoc = ({ n, title, source, ref, path }: { n: number; title: string; source: string; ref: string; path: string }) => ({
  id: `A-${String(n)}`,
  title,
  status: "下書き",
  tags: [],
  created: "2026-12-10T00:00:00+00:00",
  updated: "2026-12-10T00:00:00+00:00",
  external: { source, ref, path },
});

const EXTERNAL_DOCS = [...DOCS, externalDoc({ n: 4, title: "台本 1", source: "ext", ref: "develop", path: "content/scripts/s1.mark.md" })];

/** 外部の資料 40 件（A-11〜A-50） */
const MANY_EXTERNAL_DOCS = Array.from({ length: 40 }, (_, index) => externalDoc({ n: index + 11, title: `台本 ${String(index + 1)}`, source: "ext", ref: "develop", path: `content/scripts/s${String(index + 1)}.mark.md` }));

const HTML_EXTERNAL_DOCS = [...DOCS, externalDoc({ n: 4, title: "配信の画面の見本", source: "ext", ref: "develop", path: "content/pages/stream-layout.html" })];

const LONG_EXTERNAL_DOCS = [
  ...DOCS,
  externalDoc({ n: 4, title: "配信の冒頭のあいさつと、視聴者からのコメントを拾って話題を広げる流れを決めた台本の長いタイトルの資料", source: "aituber-characters-and-scripts", ref: "feature/script-writing-rules-for-long-stream", path: "content/scripts/2026/12/opening-greeting-and-comment-pickup.mark.md" }),
];

/** 記録の資料と、端末の保存領域の表示の上書きを用意する */
const prepare = ({ docs, prefs }: { docs: unknown[]; prefs: Record<string, unknown> }) => () => {
  localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  worker.use(http.get("*/api/records", () => HttpResponse.json({ ...RECORDS, docs })));
  return () => {
    localStorage.removeItem(PREFS_KEY);
  };
};

const meta = {
  title: "Features/Docs/DocsScreen",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  beforeEach: prepare({ docs: DOCS, prefs: { favorites: ["A-1"] } }),
  args: { path: "/?tab=docs&sort=id", screen: Screen },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** カードの一覧。お気に入りの A-1 の右上に塗った星を出し、先頭に並べる。ほかのカードの星は線だけ */
export const FavoritesFirst: Story = {};

/** 「お気に入りを一番上にする」をオフにした。カードは並べ替えの順のまま、星だけを出す */
export const FavoritesFirstOff: Story = { beforeEach: prepare({ docs: DOCS, prefs: { favorites: ["A-1"], favoritesFirst: false } }) };

/** カードの星を押して A-3 を登録した。A-3 の星を塗り、お気に入りの中の順で先頭に並ぶ。詳細パネルは開かない */
export const ToggleOnCard: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const star = await canvas.findByRole("button", { name: "お気に入りの置き場所の比較をお気に入りに登録" });
    await userEvent.click(star);
    await expect(await canvas.findByRole("button", { name: "お気に入りの置き場所の比較をお気に入りに登録", pressed: true })).toBeInTheDocument();
  },
};

/** ボード。星を出すだけで、列の中の並びは変えない */
export const Board: Story = { args: { path: "/?tab=docs&view=board&sort=id" } };

/** 表。一番左の星の列でお気に入りの行の星を塗る */
export const Table: Story = { args: { path: "/?tab=docs&view=table" } };

/** 表を星の列で昇順に並べた。お気に入りが先頭で、見出しの `aria-sort` は ascending */
export const TableSortedByFavorite: Story = { args: { path: "/?tab=docs&view=table&sort=favorite" } };

/** 「お気に入りだけを表示する」をオンにした。カードは A-1 だけ */
export const FavoritesOnly: Story = { beforeEach: prepare({ docs: DOCS, prefs: { favorites: ["A-1"], favoritesOnly: true } }) };

/** 「お気に入りだけを表示する」をオンにして、お気に入りが 1 件も無い。該当なしの文言を出す */
export const FavoritesOnlyNone: Story = { beforeEach: prepare({ docs: DOCS, prefs: { favorites: [], favoritesOnly: true } }) };

/** 記録に無い A-9 が端末の保存領域のお気に入りに残っている。A-9 のカードは出さず、A-1 だけを先頭に並べる */
export const MissingFavorite: Story = { beforeEach: prepare({ docs: DOCS, prefs: { favorites: ["A-9", "A-1"] } }) };

/** 長いタイトル。星はカードの右上に留まり、タイトルは星と重ならずに折り返す */
export const LongText: Story = { beforeEach: prepare({ docs: LONG_DOCS, prefs: { favorites: ["A-1", "A-2"] } }) };

/** 資料 40 件のうち 3 件がお気に入り。お気に入りが先頭の 3 枚に並ぶ */
export const Many: Story = { beforeEach: prepare({ docs: MANY_DOCS, prefs: { favorites: ["A-7", "A-20", "A-33"] } }) };

/** 240 件のカードの 1 ページ目。一覧の下に件数とページの番号を留める */
export const Paged: Story = { beforeEach: prepare({ docs: pagedDocs(240), prefs: { favorites: [] } }), args: { screen: FramedScreen } };

/** 202 件のカードの最後のページ。件数が少なくても、ページの切り替えは画面の下端に留まる */
export const PagedLast: Story = {
  beforeEach: prepare({ docs: pagedDocs(202), prefs: { favorites: [] } }),
  args: { screen: FramedScreen },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "5 ページ" }));
    await expect(await canvas.findByText("202 件中 201〜202 件")).toBeVisible();
  },
};

/** 240 件の表の 2 ページ目 */
export const PagedTable: Story = {
  beforeEach: prepare({ docs: pagedDocs(240), prefs: { favorites: [] } }),
  args: { screen: FramedScreen, path: "/?tab=docs&view=table&sort=id" },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "次のページ" }));
    await expect(await canvas.findByText("240 件中 51〜100 件")).toBeVisible();
  },
};

/** 240 件の表の差分の表示。変更のある資料を含む 2・5 ページの番号にマーカーを付ける */
export const PagedTableDiff: Story = {
  beforeEach: () => {
    const restore = prepare({ docs: pagedDocs(240), prefs: { favorites: [] } })();
    worker.use(http.get("*/api/records", () => HttpResponse.json({ ...RECORDS, docs: pagedDocs(240), changes: PAGED_CHANGES })));
    return restore;
  },
  args: { screen: FramedScreen, path: "/?tab=docs&view=table&sort=id&diff=V-1" },
};

/** 240 件のボード。状態の列ごとにページに分け、列の下に番号を留める */
export const PagedBoard: Story = { beforeEach: prepare({ docs: pagedDocs(240), prefs: { favorites: [] } }), args: { screen: FramedScreen, path: "/?tab=docs&view=board&sort=id" } };

/** 240 件のボードで、最後の列（完成）を 2 ページ目に切り替えた。狭い幅でも、切り替えた列の先頭が見える */
export const PagedBoardTurned: Story = {
  beforeEach: prepare({ docs: pagedDocs(240), prefs: { favorites: [] } }),
  args: { screen: FramedScreen, path: "/?tab=docs&view=board&sort=id" },
  play: async ({ canvasElement }) => {
    const pager = within(await within(canvasElement).findByRole("navigation", { name: "完成の列のページ" }));
    await userEvent.click(await pager.findByRole("button", { name: "次のページ" }));
    await expect(await within(canvasElement).findByText("資料 151 の比較")).toBeInTheDocument();
  },
};

/** 上限を超える: 1,000 件の表の 2 ページ目 */
export const OverLimit: Story = {
  beforeEach: prepare({ docs: pagedDocs(1000), prefs: { favorites: [] } }),
  args: { screen: FramedScreen, path: "/?tab=docs&view=table&sort=id" },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "次のページ" }));
    await expect(await canvas.findByText("1,000 件中 51〜100 件")).toBeVisible();
  },
};

/** 資料が 0 件 */
export const Empty: Story = { beforeEach: prepare({ docs: [], prefs: { favorites: ["A-1"] } }) };

/** 詳細パネルで A-2 を開いている間のカード。A-2 のカードを選択中の強調（枠と背景）で示す */
export const SelectedInCards: Story = { args: { path: "/?tab=docs&sort=id&id=A-2" } };

/** 詳細パネルで A-2 を開いている間の表。A-2 の行を選択中の強調（背景）で示し、固定した列も同じ背景にする */
export const SelectedInTable: Story = { args: { path: "/?tab=docs&view=table&id=A-2" } };

/** 詳細パネルで A-2 を開いている間のボード */
export const SelectedInBoard: Story = { args: { path: "/?tab=docs&view=board&sort=id&id=A-2" } };

/** 資料のタブ。外部の資料 A-4 は並べず、ワークスペースで作った A-1〜A-3 のみを並べる */
export const WorkspaceOnly: Story = { beforeEach: prepare({ docs: EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }) };

/** 資料のタブの表。「配信元」の列を出さない */
export const WorkspaceOnlyTable: Story = { beforeEach: prepare({ docs: EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }), args: { path: "/?tab=docs&view=table" } };

/** 「外部」タブのカード。外部の資料 A-4 のみを並べ、タイトルの下に「外部」の札と配信元 ext・ブランチ develop を出す */
export const ExternalDoc: Story = { beforeEach: prepare({ docs: EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }), args: { path: "/?tab=external&sort=id", screen: ExternalScreen } };

/** 「外部」タブのボード。A-4 は登録の時点の状態の下書きの列に、「外部」の札と配信元・ブランチを持つカードで出る */
export const ExternalDocBoard: Story = { beforeEach: prepare({ docs: EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }), args: { path: "/?tab=external&view=board&sort=id", screen: ExternalScreen } };

/** 「外部」タブの表。「配信元」の列に A-4 の札と配信元・ブランチを出す */
export const ExternalDocTable: Story = { beforeEach: prepare({ docs: EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }), args: { path: "/?tab=external&view=table", screen: ExternalScreen } };

/** 「外部」タブの長いタイトル・配信元・ブランチ。配信元とブランチの文字はカードの幅で省略記号を付けて切り、全文はツールチップに出す */
export const ExternalDocLongText: Story = { beforeEach: prepare({ docs: LONG_EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }), args: { path: "/?tab=external&sort=id", screen: ExternalScreen } };

/** 「外部」タブに外部の資料 40 件。カードを並べ、資料のタブの件数には含めない */
export const ExternalDocMany: Story = { beforeEach: prepare({ docs: [...DOCS, ...MANY_EXTERNAL_DOCS], prefs: { favorites: [] } }), args: { path: "/?tab=external&sort=id", screen: ExternalScreen } };

/** 「外部」タブで外部の資料が 0 件。一覧の代わりに、無い理由と登録の方法を出す */
export const ExternalDocEmpty: Story = {
  beforeEach: prepare({ docs: DOCS, prefs: { favorites: ["A-1"] } }),
  args: { path: "/?tab=external", screen: ExternalScreen },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByText(/外部の資料はありません。/)).toBeVisible();
  },
};

/** 「外部」タブを表で開き、外部の資料が 0 件。表の空の行の代わりに、無い理由と登録の方法を出す */
export const ExternalDocEmptyTable: Story = {
  beforeEach: prepare({ docs: DOCS, prefs: { favorites: ["A-1"] } }),
  args: { path: "/?tab=external&view=table", screen: ExternalScreen },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByText(/外部の資料はありません。/)).toBeVisible();
  },
};

/** HTML の外部の資料 A-4 の「外部」タブのカード。形式の札は `external.path` の拡張子から `HTML` にする */
export const ExternalDocHtml: Story = { beforeEach: prepare({ docs: HTML_EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }), args: { path: "/?tab=external&sort=id", screen: ExternalScreen } };

/** HTML の外部の資料の「外部」タブの表。形式の列は A-4 を `HTML` にし、形式の絞り込みで `HTML` を選ぶと A-4 が残る */
export const ExternalDocHtmlTable: Story = { beforeEach: prepare({ docs: HTML_EXTERNAL_DOCS, prefs: { favorites: ["A-1"] } }), args: { path: "/?tab=external&view=table", screen: ExternalScreen } };
