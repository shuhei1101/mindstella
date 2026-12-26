// パネルとドロワーを閉じた後にフォーカスを移す要素を画面から検索し、フォーカスを移して記録する

/** パネルかドロワーを開くトップバーのボタンの種類 */
export type OpenerName = "comments" | "pending" | "display" | "filter";

/** パネルかドロワーを開くトップバーのボタン。画面に無ければ null */
export const openerButton = (name: OpenerName): HTMLElement | null => document.querySelector<HTMLElement>(`[data-focus="open:${name}"]`);

/** 開いている左のパネルの見出し。開いていなければ null */
export const leftPanelHeading = (): HTMLElement | null => document.querySelector<HTMLElement>("[data-side-panel] h2");

/** 左のパネルより前に出した右のパネルの見出し。前に出していなければ null */
export const raisedPanelHeading = (): HTMLElement | null => document.querySelector<HTMLElement>("[data-raised] h2");

/** 開いている一覧の画面の項目追加のボタン。画面に無ければ null */
export const addItemButton = (): HTMLElement | null => document.querySelector<HTMLElement>('[data-focus="add-item"]');

/** 後ろの一覧に描いている項目の、フォーカスを受ける要素（ボードのカードか、表の行とカードのタイトルのボタン）。一覧に無ければ null */
export const listedItem = (id: string): HTMLElement | null => {
  const key = CSS.escape(id);
  // 表は行も指定する（ほかの行の「前提」などの列も、項目の ID を持つボタンを描く）
  return document.querySelector<HTMLElement>(`mdmark-view [data-key="${key}"], tr[data-id="${key}"] button[data-id="${key}"], [data-card="${key}"] button[data-id="${key}"]`);
};

/** 「CLAUDE.md」タブの一覧で、そのファイルを開く行。一覧に無ければトップバーの「CLAUDE.md」タブ */
export const claudeMdOpener = (id: string): HTMLElement | null =>
  document.querySelector<HTMLElement>(`[data-claude-md="${CSS.escape(id)}"]`) ?? document.querySelector<HTMLElement>('[data-tab="claude-md"]');

/** 閉じた処理がフォーカスを移した要素。フォーカスが離れるまで持つ */
let returned: Element | null = null;

/** フォーカスが離れたら、記録を削除する */
const forgetOnBlur = (element: HTMLElement): void => {
  element.addEventListener("blur", () => { returned = null; }, { once: true });
};

/** 閉じた処理が移した要素として記録してから、`element` へフォーカスを移す。フォーカスを受けたかを返却する */
export const focusReturned = (element: HTMLElement): boolean => {
  // focusin は focus() の中で発生するため、先に記録する
  returned = element;
  element.focus();
  if (document.activeElement !== element) {
    returned = null;
    return false;
  }
  forgetOnBlur(element);
  return true;
};

/** フォーカスを移さずに、今フォーカスがある要素を、閉じた処理が移した要素と同じく記録する。フォーカスがどの要素にも無ければ何もしない */
export const markFocusReturned = (): void => {
  const active = document.activeElement;
  if (!(active instanceof HTMLElement) || active === document.body) return;
  returned = active;
  forgetOnBlur(active);
};

/** 閉じた処理がフォーカスを移した要素で、その後にフォーカスが離れていないか */
export const isReturnedFocus = (element: Element | null): boolean => element !== null && element === returned;
