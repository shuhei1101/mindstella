// Esc を先に受ける部品が開いているかと、一番手前のモーダルを、画面の要素から検出する
//
// `defaultPrevented` では判定しない。外枠は `document` へ先に登録するため、後から登録する部品の `preventDefault` が間に合わず、呼ばない部品もある。
// 一番手前のモーダルは、文書の順のみでは決まらない（確認ダイアログは、起動時に描いた外側の要素の中に、`z-index` を加えて描かれる）。
// 確認ダイアログの処理は起動時に登録されて先に閉じるため、押した時点の状態を、アプリの最初の描画で登録した `watchEscapeState` が記録する。

/** 開いている間、押した場所によらず Esc で閉じる部品 */
const OPEN_ANYWHERE = [
  '[data-tooltip-layer][data-escape="own"]',
  ".mdmark-comment-popover",
  ".mdmark-fn-ref.is-open",
  ".mdmark-term-wrap.is-open",
  ".mdmark-diagram-tip:not([hidden])",
  ".mdmark-filter-drawer:not([hidden])",
  ".mdmark-table-menu-panel:not([hidden])",
].join(",");

/** 中で押した場合にのみ Esc で閉じる部品 */
const OPEN_AROUND_TARGET = [
  "[data-mantine-escape-popover]",
  ".mdmark-copy-panel",
  ".mdmark-side-toc[data-open]",
  ".map-band:not(.is-idle) .map-band-steps",
].join(",");

/** 図の中で押した Esc を受ける、書き出しのメニューと選択 */
const DIAGRAM_ACTIVE = ".mdmark-diagram-export:not([hidden]),[data-selected],.is-selected";

/** 図のグループの外へ戻るボタンが有効 */
const DIAGRAM_ENTERED = '[data-tool="back"]:not(:disabled)';

/** 押した要素を含む図が Esc を受けるか。シーケンス図は Esc で外へ戻らない */
const isDiagramActive = (target: Element): boolean => {
  const diagram = target.closest(".mdmark-diagram");
  if (diagram === null) return false;
  if (diagram.querySelector(DIAGRAM_ACTIVE) !== null) return true;
  return diagram.querySelector(DIAGRAM_ENTERED) !== null && diagram.querySelector(".map-participant") === null;
};

/** Esc で自分のみを閉じる部品が開いているか、Esc で選択を解除する図にフォーカスがあるか */
export const hasOpenOverlay = (target: EventTarget | null): boolean => {
  if (document.querySelector("#term-tip")?.matches(":popover-open") === true) return true;
  if (document.querySelector(OPEN_ANYWHERE) !== null) return true;
  return target instanceof Element && (target.closest(OPEN_AROUND_TARGET) !== null || isDiagramActive(target));
};

/** Mantine がモーダルの外側の要素に指定する重なり順（無ければ 0） */
const stackingOf = (modal: Element): number => Number(modal.closest<HTMLElement>('[style*="--mb-z-index"]')?.style.getPropertyValue("--mb-z-index") ?? 0);

/** 一番手前のモーダル。ブラウザのダイアログ・重なり順の大きいモーダル・文書の順で後のモーダルの順に優先する */
export const frontModal = (): Element | null => {
  const native = [...document.querySelectorAll("dialog[open]")].at(-1);
  if (native !== undefined) return native;
  return [...document.querySelectorAll('[aria-modal="true"]:not([data-side-panel])')].reduce<Element | null>((front, modal) => (front === null || stackingOf(modal) >= stackingOf(front) ? modal : front), null);
};

/** Esc を押した時点の重なり */
export type EscapeState = {
  /** 手前の部品が Esc を受けるか */
  overlay: boolean;
  /** 一番手前のモーダル */
  modal: Element | null;
};

const states = new WeakMap<Event, EscapeState>();

/** Esc を押した時点の状態。先に動いた処理がモーダルを閉じても、同じイベントでは最初に求めた値を返却する */
export const escapeStateOf = (event: KeyboardEvent): EscapeState => {
  const recorded = states.get(event);
  if (recorded !== undefined) return recorded;
  const state = { overlay: hasOpenOverlay(event.target), modal: frontModal() };
  states.set(event, state);
  return state;
};

/** Esc を押した時点の状態の記録を始め、やめる関数を返却する。モーダルの処理より先に登録する */
export const watchEscapeState = (): (() => void) => {
  const onKeyDown = (event: KeyboardEvent): void => {
    if (event.key === "Escape") escapeStateOf(event);
  };
  window.addEventListener("keydown", onKeyDown, true);
  return () => { window.removeEventListener("keydown", onKeyDown, true); };
};
