// mdmark の部品のカスタム要素（`<mdmark-view>`・`<mdmark-comments>`・`<mdmark-map>`・`<mdmark-table>`）に指定するプロパティとイベントの型
// mdmark は配信の URL から実行時に読み込み npm の依存に無いため、mindstella が指定するものだけを mdmark の『API』の型に合わせて持つ
import type { AriaRole, CSSProperties, ReactNode, Ref } from "react";

/** `<mdmark-comments>` の `matchIgnore` に指定する記号（サーバーの `locations.py` の `MARK_CHARS` と同じ値） */
export const COMMENT_MATCH_IGNORE = "*_~`\\|#>";

/** `<mdmark-view>` の `items` の 1 要素 */
export type MdmarkViewItem = {
  /** 項目のキー。記録の項目の ID か、保存待ちの追加の `add:{保存待ちの編集の ID}` */
  key: string;
  /** 列名をキーにした値 */
  values: Record<string, string>;
};

/** `<mdmark-view>` の `boardColumns` の、ボードの 1 列の指定 */
export type MdmarkViewBoardColumn = {
  /** 列の見出しに、カードの数の代わりに出す件数 */
  count: number;
  /** 列の、カードの一覧か 0 件の文言の後に配置する要素。描き直しても同じ要素を配置し、中のフォーカスを保つ */
  footer: HTMLElement;
};

/** 読み込んだ mdmark の `<mdmark-view>` が `boardColumns` を持つか（`v0.17.2` までのタグは持たない） */
export const supportsBoardColumns = (): boolean => "boardColumns" in (customElements.get("mdmark-view")?.prototype ?? {});

/** `<mdmark-view>` に指定するプロパティとイベントの受け取り */
export type MdmarkViewAttributes = {
  columns: string[];
  items: MdmarkViewItem[];
  /** ボードで列に分ける列名 */
  group: string;
  /** ボードの列にする値の並び。0 件の値も列にする */
  order: string[];
  /** 列の値をキーにした、0 件の列に出す文言 */
  columnEmptyText: Record<string, string>;
  /** 列の値をキーにした、列ごとの件数と末尾の要素 */
  boardColumns: Record<string, MdmarkViewBoardColumn> | undefined;
  viewSwitch: boolean;
  filterDrawer: boolean;
  /** 要素の幅がこの値（px）以下のとき、列を縦に並べる */
  stackMaxWidth: number;
  dragScroll: boolean;
  /** 要素の高さに収め、ボードの中で縦・横にスクロールさせる */
  fill: boolean;
  renderCard: (item: MdmarkViewItem) => Node;
  /** 選択中の項目の `key` */
  selected: string | undefined;
  "onmdmark-item-click": (event: CustomEvent<{ key: string }>) => void;
};

/** `mdmark-comment-quote` の `detail` */
export type MdmarkCommentQuote = {
  /** 選んだ文字（前後の空白を除いたもの） */
  quote: string;
  /** 選んだ文字の直前の、描いた本文の文字（32 文字まで） */
  prefix: string;
  /** 選んだ文字の直後の、描いた本文の文字（32 文字まで） */
  suffix: string;
};

/** `<mdmark-comments>` の `comments` の 1 要素 */
export type MdmarkComment = MdmarkCommentQuote & {
  /** レビュー中のコメントかスレッドの ID */
  id: string;
  /** 吹き出しに出す本文 */
  body: string;
};

/** `<mdmark-comments>` の `selectionActions` の 1 要素。文字列を選んだときにコメントのボタンの直後に並べるアイコンだけのボタン */
export type MdmarkSelectionAction = {
  /** 押されたボタンを見分ける値。`mdmark-selection-action` の `detail.id` に入る */
  id: string;
  /** `aria-label` とツールチップの文言 */
  label: string;
  /** Lucide のアイコン名 */
  icon: string;
};

/** `mdmark-selection-action` の `detail` */
export type MdmarkSelectionActionDetail = MdmarkCommentQuote & {
  /** 押されたボタンの `MdmarkSelectionAction.id` */
  id: string;
};

/** `<mdmark-comments>` の `selectionActions` に指定する検索のボタン（文言とアイコンは選んだ箇所のコメントの起点の検索のボタンと同じ） */
export const SEARCH_SELECTION_ACTION: MdmarkSelectionAction = { id: "search", label: "選んだ文字列で検索", icon: "search" };

/** `<mdmark-comments>` に指定するプロパティとイベントの受け取り */
export type MdmarkCommentsAttributes = {
  comments: MdmarkComment[];
  /** 真でコメントのボタンを押しても入力欄を開かず、`mdmark-comment-quote` を送信する */
  externalForm: boolean;
  children: ReactNode;
  "onmdmark-comment-quote": (event: CustomEvent<MdmarkCommentQuote>) => void;
  /** 空白とこの文字列に含む文字を、本文の文字とコメントの両方から除外してから箇所を探す */
  matchIgnore: string;
  /** 文字列を選んだときにコメントのボタンの直後に並べるボタン */
  selectionActions: MdmarkSelectionAction[];
  "onmdmark-selection-action": (event: CustomEvent<MdmarkSelectionActionDetail>) => void;
};

/** `<mdmark-map>` の `options` のうち、mindstella が指定するもの */
export type MdmarkMapOptions = {
  /** 差分を出す変更前の Mermaid */
  before: string | undefined;
  wheelZoom: boolean;
  /** 真で図の枠を要素の高さいっぱいに広げ、図の全体を幅と高さの両方で収める倍率で描く */
  fill: boolean;
  /** map が描かない種類の図の表示 */
  unsupported: "notice" | "mermaid";
};

/** `<mdmark-map>` に指定するプロパティ */
export type MdmarkMapAttributes = {
  /** 図の Mermaid の記法 */
  source: string;
  options: MdmarkMapOptions;
};

/** `<mdmark-table>` の `rows` の 1 要素 */
export type MdmarkTableRow = {
  key: string;
  /** 列のキーごとの値 */
  values: Record<string, string | null>;
};

/** `<mdmark-table>` の `columns` の 1 要素のうち、mindstella が指定するもの */
export type MdmarkTableColumn = {
  key: string;
  title: string;
  /** `false` で並べ替えない */
  sortable?: boolean | undefined;
  /** 列の幅（`min`・`max` の単位は em）。セルに入力欄やボタンを描く列は、中身が収まる幅を指定する */
  width?: { mode?: "auto" | "wrap" | "nowrap"; min?: number; max?: number } | undefined;
  /** セルの中身を返却する関数。`cellRenderer` で作る */
  render?: MdmarkCellRender | undefined;
};

/** `<mdmark-table>` が `render` に指定する引数（v0.15.0 までは `(値, 行)`、それより後は `{ value, row }`） */
type MdmarkCellArgs = { value: unknown; row: MdmarkTableRow };

/** `<mdmark-table>` が呼ぶセルの描き方。ワークスペースは mdmark のバージョンを固定できるため、どちらの呼ばれ方も受ける */
// eslint-disable-next-line local/object-params -- 古いバージョンの mdmark が位置引数で呼ぶ
export type MdmarkCellRender = (args: unknown, legacyRow?: MdmarkTableRow) => Node;

/** 行からセルの中身を描く関数を、`<mdmark-table>` の `render` にする */
export const cellRenderer =
  (draw: (row: MdmarkTableRow) => Node): MdmarkCellRender =>
  (args, legacyRow) =>
    // 2 つ目の引数がある: `(値, 行)` で呼ぶ版。無い: `{ value, row }` で呼ぶ版
    draw(legacyRow ?? (args as MdmarkCellArgs).row);

/** `<mdmark-table>` に指定するプロパティ */
export type MdmarkTableAttributes = {
  columns: MdmarkTableColumn[];
  rows: MdmarkTableRow[];
  /** 除外する機能を `enabled: false` で指定する */
  features: Record<string, { enabled: false }>;
};

/** JSX の要素に共通で指定する属性 */
type ElementBase<T extends HTMLElement = HTMLElement> = { ref?: Ref<T>; className?: string; style?: CSSProperties; key?: string; hidden?: boolean; role?: AriaRole };

declare module "react" {
  // eslint-disable-next-line @typescript-eslint/no-namespace -- React の JSX の型の拡張
  namespace JSX {
    // eslint-disable-next-line @typescript-eslint/consistent-type-definitions -- React の型と宣言を併合するため interface にする
    interface IntrinsicElements {
      "mdmark-view": Partial<MdmarkViewAttributes> & ElementBase;
      "mdmark-comments": Partial<MdmarkCommentsAttributes> & ElementBase;
      "mdmark-map": Partial<MdmarkMapAttributes> & ElementBase;
      "mdmark-table": Partial<MdmarkTableAttributes> & ElementBase;
    }
  }
}
