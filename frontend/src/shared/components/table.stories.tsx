// 表のストーリー（部品設計『表.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn, userEvent, within } from "storybook/test";

import { StatusMark } from "@/shared/components/icon";
import { commonColumns, favoriteColumn } from "@/shared/components/list-columns";
import { Table, type Row, type TableColumn } from "@/shared/components/table";
import { sampleRecordLookup } from "@/testing/record-lookup";

import classes from "./table.stories.module.css";

/** 確信度の並び（並べ替え・絞り込みの値の順） */
const CONFIDENCE_ORDER = ["高", "中", "低"];

/** 縦にスクロールした表の位置（px）。行の途中で見出し行に重ねる */
const SCROLLED_ROWS_TOP = 44;

/** 表の列の定義 */
const columns: TableColumn[] = [
  { key: "id", label: "ID" },
  { key: "title", label: "タイトル", fixed: true },
  { key: "conf", label: "確度", filterable: true, order: CONFIDENCE_ORDER },
  {
    key: "status",
    label: "状態",
    filterable: true,
    cell: (row) => (
      <span className={classes.label}>
        <StatusMark status={String(row["status"])} />
        {String(row["status"])}
      </span>
    ),
  },
];

/** 表の行 */
const rows: Row[] = [
  { id: "D-1", title: "プレビューの画面の分け方", conf: "高", status: "決定済み" },
  { id: "D-2", title: "ネットワークで扱う項目の数の上限", conf: "中", status: "未決定" },
  { id: "D-3", title: "資料の状態の値", conf: "高", status: "要見直し" },
  { id: "D-4", title: "デザインスタイルの選び方", conf: "低", status: "保留" },
];

/** 差分のマーカーとコメントのマーカーを付ける行を追加した行 */
const markedRows: Row[] = [
  ...rows,
  { id: "D-5", title: "変更履歴に持たせる回数の既定", conf: "中", status: "決定済み" },
  { id: "D-37", title: "差分の表示から抜ける操作の置き場所", conf: "高", status: "未決定" },
];

const meta = {
  title: "Shared/Table",
  component: Table,
  args: { kind: "decisions", lookup: sampleRecordLookup, columns, rows, onSort: fn(), onFilter: fn(), onPin: fn(), onHiddenColumnsChange: fn(), onResetColumns: fn(), onOpenItem: fn() },
} satisfies Meta<typeof Table>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 通常。並べ替えのマーカーは見出しにホバーかフォーカスしたときだけ出す。チップの行の右端に列のアイコンと「列の表示」のボタンを配置し、チップの行と表の間を 12px 空ける */
export const Default: Story = {};

/** タイトルで昇順。向きの矢印を出し、`aria-sort="ascending"` */
export const SortedAsc: Story = { args: { sort: { key: "title", dir: "asc" } } };

/** タイトルで降順。`aria-sort="descending"` */
export const SortedDesc: Story = { args: { sort: { key: "title", dir: "desc" } } };

/** 確信度 = 高で絞り込み中。表の上にチップと「すべて解除」を並べる。列の見出しには並べ替えとピン留めだけを配置し、絞り込みのボタンを出さない */
export const Filtered: Story = { args: { filters: { conf: ["高"] } } };

/** ID の列までピン留め。押した列のボタンだけが押された見た目で、固定した列の境に影 */
export const Pinned: Story = { args: { pinTo: "id" } };

/** 長いタイトル。タイトルの列は折り返し、ほかの列は崩れない */
export const LongTitle: Story = {
  args: {
    rows: [
      {
        id: "D-5",
        title: "プレビューの画面を、記録の種類ごとにマップ・ボード・カード・表のどれで読み返せるようにするか、狭い幅ではどの列を畳むかを含めて決める",
        conf: "中",
        status: "未決定",
      },
      ...rows,
    ],
  },
};

/** 該当なし（ピン留め中）。表の場所に該当なしと次の操作を書き込み、横にスクロールしても文言は表のブロックの左に留める */
export const NoMatch: Story = { args: { filters: { conf: ["中"] }, pinTo: "id", rows: rows.slice(0, 1) } };

/** 差分の表示の間。変えた行のタイトルの右に ●、追加した行に + を配置し、マーカーの無い行は変わらない */
export const Marked: Story = { args: { rows: markedRows, marks: { "D-5": "changed", "D-37": "new" } } };

/** コメントを書き込んだ行。タイトルの右に差分のマーカー、その後ろにコメントのマーカーを配置し、マーカーの無い行は変わらない */
export const Commented: Story = { args: { rows: markedRows, marks: { "D-5": "changed" }, comments: { "D-5": 1, "D-37": 12 } } };

/** 取り下げた行。タイトルの右に取り下げの札、その後ろに差分のマーカーを配置し、行の文字を薄くする。取り下げていない行は変わらない。ホバー・フォーカスの見せ方はほかの行と同じ */
export const Withdrawn: Story = {
  args: { rows: [...rows, { id: "R-1", title: "別の調査で足りた調査", conf: "中", status: "決定済み", withdrawn: true }], marks: { "R-1": "changed" } },
};

/** 列の表示のポップオーバーを開いている。タイトルは「列の表示」。タイトルの列は除外できない */
export const ColumnsPopover: Story = {
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getByRole("button", { name: "列の表示" }));
  },
};

/** 用語集で、用語に「移し」を含む行に絞っている。表の上に「用語に「移し」を含む」のチップと「すべて解除」を並べる。英数字で終わる列名（ID）は「ID に「G-」を含む」のように空白を挟む。列の見出しに絞り込みのボタンを出さない */
export const TextFiltered: Story = {
  args: {
    kind: "terms",
    columns: [
      { key: "id", label: "ID" },
      { key: "title", label: "用語", fixed: true },
      { key: "meaning", label: "意味" },
      { key: "aliases", label: "別名" },
      { key: "avoid", label: "使わない表記" },
      { key: "tags", label: "タグ", filterable: true },
    ],
    rows: [
      { id: "G-1", title: "移し替え", meaning: "ワークスペースを今の版へ直すこと", aliases: ["マイグレーション"], avoid: [], tags: ["mindstella"] },
      { id: "G-2", title: "ワークスペース", meaning: "話し合いの記録を置くフォルダ", aliases: [], avoid: [], tags: ["mindstella"] },
      { id: "G-3", title: "検討事項", meaning: "決めたいこと", aliases: [], avoid: [], tags: [] },
    ],
    filters: { "~title": ["移し"], "~id": ["G-"] },
  },
};

/** タグの列を持つ列の定義 */
const taggedColumns: TableColumn[] = [...columns, { key: "tags", label: "タグ", filterable: true }];

/** タグを持つ行 */
const taggedRows: Row[] = [
  { id: "D-1", title: "プレビューの画面の分け方", conf: "高", status: "決定済み", tags: ["画面"] },
  { id: "D-2", title: "ネットワークで扱う項目の数の上限", conf: "中", status: "未決定", tags: ["保存"] },
  { id: "D-3", title: "資料の状態の値", conf: "高", status: "要見直し", tags: ["画面", "保存"] },
  { id: "D-4", title: "デザインスタイルの選び方", conf: "低", status: "保留", tags: [] },
];

/** タグ「画面」と「保存」をどれかを含むで絞っている。どちらかのタグを持つ行を出し、チップは「タグ（どれかを含む）: {名前}」 */
export const TagMatchAny: Story = { args: { columns: taggedColumns, rows: taggedRows, filters: { tags: ["画面", "保存"] }, tagMatch: "any" } };

/** タグの列のタグを押せる。タグを押すと `onSelectTag` だけが呼ばれ、行のタイトルを押したときだけ詳細を開く */
export const SelectableTags: Story = { args: { columns: taggedColumns, rows: taggedRows, onSelectTag: fn() } };

/** 簡易で表せないタグの条件で絞った行を受けた。チップの先頭に式を文にしたチップを出す */
export const TagExpr: Story = { args: { tagExprText: "「画面」を含む かつ 「廃止」を含まない", onClearTagExpr: fn() } };

/** 作成日時・更新日時の列を追加した検討事項の列 */
const datetimeColumns: TableColumn[] = [...columns, commonColumns().created, commonColumns().updated];

/** 作成日時・更新日時を持つ行 */
const datedRows: Row[] = rows.map((row, position) => ({ ...row, created: `2026-11-0${String(position + 1)}T01:15:00+00:00`, updated: `2026-11-${String(20 - position * 3)}T09:40:00+00:00` }));

/** 作成日時・更新日時の列を持つ表。日時のセルは JST の日時を折り返さずに出す */
export const DatetimeColumns: Story = { args: { columns: datetimeColumns, rows: datedRows } };

/** 更新日時の新しい順。更新日時の見出しに向きの矢印を出し、`aria-sort="descending"` */
export const SortedByUpdatedDesc: Story = { args: { columns: datetimeColumns, rows: datedRows, sort: { key: "updated", dir: "desc" } } };

/** タイトルに記録にある D-1 と記録に無い D-99 を持つ行。D-1 は点線の下線のマーカーにし、乗せるとタイトルと状態のツールチップを出す */
export const TitleIdMarkers: Story = { args: { rows: [{ id: "D-5", title: "D-1 の比較（D-99 は除く）", conf: "高", status: "未決定" }, ...rows.slice(1)] } };

/** お気に入りの D-2 を持つ星の列 */
const favoriteColumns: TableColumn[] = [favoriteColumn({ favorites: new Set(["D-2"]), onToggle: () => undefined }), ...columns];

/** 一番左の星の列。お気に入りの D-2 の星を塗り、ほかの行は線だけ。「列の表示」で除外できない */
export const FavoriteColumn: Story = { args: { columns: favoriteColumns } };

/** 星の列で昇順。お気に入りの D-2 が先頭で、見出しの `aria-sort="ascending"` */
export const FavoriteColumnSortedAsc: Story = { args: { columns: favoriteColumns, sort: { key: "favorite", dir: "asc" } } };

/** 星の列で降順。お気に入りの D-2 が末尾で、見出しの `aria-sort="descending"` */
export const FavoriteColumnSortedDesc: Story = { args: { columns: favoriteColumns, sort: { key: "favorite", dir: "desc" } } };

/** 利用者が案を選んだ行。タイトルの右に案の選択のマーカーを出し、コメントのマーカーとは別に並べる */
export const Chosen: Story = { args: { rows: markedRows, chosen: new Set(["D-5", "D-37"]), comments: { "D-37": 2 } } };

/** 詳細パネルで開いている項目の行を選択中の面で強調する */
export const Selected: Story = { args: { selectedId: rows[1]?.id } };

/** 留めた列のセルも、開いている項目の行は選択中の面にする */
export const SelectedPinned: Story = { args: { selectedId: rows[1]?.id, pinTo: "id" } };

/** 星の列・検討事項の列・タグの列 */
const scrolledColumns: TableColumn[] = [favoriteColumn({ favorites: new Set(["D-2"]), onToggle: () => undefined }), ...taggedColumns];

/** 表の高さに収まらない件数の、タグを持つ行 */
const manyTaggedRows: Row[] = Array.from({ length: 20 }, (_, position) => ({
  id: `D-${String(position + 1)}`,
  title: `検討事項 ${String(position + 1)}`,
  conf: "高",
  status: "未決定",
  tags: ["画面", "保存"],
}));

/** 表のスクロール領域を動かす */
const scrollTable = ({ canvasElement, position }: { canvasElement: HTMLElement; position: ScrollToOptions }): void => {
  within(canvasElement).getByRole("table").parentElement?.scrollTo(position);
};

/** 縦にスクロールした表。見出し行が上端に留まり、後ろへ隠れた行のタグと星は見出し行の上に出ない */
export const ScrolledRows: Story = {
  args: { columns: scrolledColumns, rows: manyTaggedRows, onSelectTag: fn() },
  decorators: [(StoryView) => <div className={classes.short}><StoryView /></div>],
  play: ({ canvasElement }) => {
    scrollTable({ canvasElement, position: { top: SCROLLED_ROWS_TOP } });
  },
};

/** タイトルの列まで固定して横にスクロールした表。固定した列の後ろへ隠れたタグは、固定した列の上に出ない */
export const ScrolledColumns: Story = {
  args: { columns: scrolledColumns, rows: manyTaggedRows, pinTo: "title", onSelectTag: fn() },
  decorators: [(StoryView) => <div className={classes.narrow}><StoryView /></div>],
  play: ({ canvasElement }) => {
    const table = within(canvasElement).getByRole("table");
    scrollTable({ canvasElement, position: { left: table.scrollWidth } });
  },
};

/** 表の幅に収まらない、数の列 */
const wideColumns: TableColumn[] = [...taggedColumns, ...Array.from({ length: 8 }, (_, position) => ({ key: `n${String(position + 1)}`, label: `数 ${String(position + 1)}`, num: true }))];

/** タイトルの列まで固定した後に表の幅が狭まり、列の幅が変わった表。横にスクロールしても、固定した列どうしが重ならず隙間もできない */
export const PinnedResized: Story = {
  args: { columns: wideColumns, rows: manyTaggedRows, pinTo: "title" },
  decorators: [(StoryView) => <div data-part="resizable" className={classes.resizable}><StoryView /></div>],
  play: async ({ canvasElement }) => {
    const frame = canvasElement.querySelector<HTMLElement>('[data-part="resizable"]');
    if (frame !== null) frame.style.width = "800px";
    // 幅の変化の通知で固定する位置を合わせ直した後に、横にスクロールする
    await new Promise((resolve) => { requestAnimationFrame(() => { requestAnimationFrame(resolve); }); });
    scrollTable({ canvasElement, position: { left: 300 } });
  },
};

/** 画面の高さの 2 倍を超える件数の行。最後の 3 行にマーカーを付ける */
const outOfViewRows: Row[] = Array.from({ length: 80 }, (_, position) => ({ id: `D-${String(position + 1)}`, title: `検討事項 ${String(position + 1)}`, conf: "高", status: "未決定" }));

/** 表の高さに収まらない行に、差分・コメント・案の選択のマーカーがある表。表の中のみが縦にスクロールし、ページ全体の高さは画面の高さを超えない */
export const MarkedOutOfView: Story = {
  args: { rows: outOfViewRows, marks: { "D-78": "changed" }, comments: { "D-79": 2 }, chosen: new Set(["D-80"]) },
  decorators: [(StoryView) => <div className={classes.short}><StoryView /></div>],
};
