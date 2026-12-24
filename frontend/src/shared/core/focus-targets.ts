// パネルとドロワーを閉じた後にフォーカスを移す要素を、画面から検索する

/** パネルかドロワーを開くトップバーのボタンの種類 */
export type OpenerName = "comments" | "pending" | "display" | "filter" | "rule";

/** パネルかドロワーを開くトップバーのボタン。画面に無ければ null */
export const openerButton = (name: OpenerName): HTMLElement | null => document.querySelector<HTMLElement>(`[data-focus="open:${name}"]`);

/** 開いている左のパネルの見出し。開いていなければ null */
export const leftPanelHeading = (): HTMLElement | null => document.querySelector<HTMLElement>("[data-side-panel] h2");

/** 開いている一覧の画面の項目追加のボタン。画面に無ければ null */
export const addItemButton = (): HTMLElement | null => document.querySelector<HTMLElement>('[data-focus="add-item"]');

/** 後ろの一覧に描いている項目の、フォーカスを受ける要素（ボードのカードか、表の行とカードのタイトルのボタン）。一覧に無ければ null */
export const listedItem = (id: string): HTMLElement | null => {
  const key = CSS.escape(id);
  // 表は行も指定する（ほかの行の「前提」などの列も、項目の ID を持つボタンを描く）
  return document.querySelector<HTMLElement>(`mdmark-view [data-key="${key}"], tr[data-id="${key}"] button[data-id="${key}"], [data-card="${key}"] button[data-id="${key}"]`);
};
