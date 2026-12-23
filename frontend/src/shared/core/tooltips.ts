// `data-tooltip` を持つ要素のホバー・フォーカス・Esc を文書で受け、1 つのツールチップの要素に文言と位置を反映する

/** ツールチップの文言を持つ属性 */
export const TOOLTIP_ATTR = "data-tooltip";

/** ツールチップを出す側を指定する属性。値が `top` の場合のみ上に出す */
export const TOOLTIP_SIDE_ATTR = "data-tooltip-side";

/** ポインターを乗せてから出すまでのミリ秒 */
const HOVER_DELAY_MS = 500;

/** ツールチップの左右と画面の端との間に空ける幅（px） */
const SCREEN_EDGE = 8;

/** ツールチップを出していても、Esc をパネル・モーダル・選んだ箇所の入口に受けさせるボタン */
const ESCAPE_THROUGH = '[aria-keyshortcuts~="Escape"],[data-selection-entry] *';

/** フォーカスを移すキー。処理が移したフォーカス（モーダルを開いた時など）では出さないため、最後に押したキーで判定する */
const FOCUS_KEYS: ReadonlySet<string> = new Set(["Tab", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"]);

/** 変換中のキーが持つ keyCode */
const COMPOSING_KEY_CODE = 229;

/** 座標（ビューポートの左上から） */
type Point = { x: number; y: number };

const anchorOf = (target: EventTarget | null): HTMLElement | null => (target instanceof Element ? target.closest<HTMLElement>(`[${TOOLTIP_ATTR}]`) : null);

const labelOf = (anchor: HTMLElement): string => anchor.getAttribute(TOOLTIP_ATTR) ?? "";

/** 変換中のキーか。`isComposing` が偽のまま届くブラウザは、`keyCode` でのみ判定できる */
// eslint-disable-next-line @typescript-eslint/no-deprecated -- 代わりの値が無い
const isComposing = (event: KeyboardEvent): boolean => event.isComposing || event.keyCode === COMPOSING_KEY_CODE;

/** ツールチップをボタンの上か下の中央に配置する。指定した側に収まらず反対側に収まるなら反対側へ移し、左右は画面の端の内側に収める */
export const placeTooltip = ({ layer, anchor }: { layer: HTMLElement; anchor: HTMLElement }): void => {
  const button = anchor.getBoundingClientRect();
  const { width, height } = layer.getBoundingClientRect();
  const { clientWidth, clientHeight } = document.documentElement;
  const fitsAbove = button.top - height >= 0;
  const fitsBelow = button.bottom + height <= clientHeight;
  const above = anchor.getAttribute(TOOLTIP_SIDE_ATTR) === "top" ? fitsAbove || !fitsBelow : !fitsBelow && fitsAbove;
  const left = Math.max(SCREEN_EDGE, Math.min(button.left + button.width / 2 - width / 2, clientWidth - SCREEN_EDGE - width));
  layer.style.left = `${String(left)}px`;
  layer.style.top = `${String(above ? button.top - height : button.bottom)}px`;
};

/** ボタンが画面にあり、ほかの要素に隠れていないか。スクロールする区画の外へ出たボタンは、その位置に別の要素がある */
const isExposed = ({ layer, anchor }: { layer: HTMLElement; anchor: HTMLElement }): boolean => {
  if (!anchor.isConnected) return false;
  const { left, top, width, height } = anchor.getBoundingClientRect();
  const hit = document.elementFromPoint(left + width / 2, top + height / 2);
  return hit !== null && (anchor.contains(hit) || layer.contains(hit));
};

/** 表示・非表示の切り替えと、表示している間の追従 */
const createDisplay = ({ layer, text }: { layer: HTMLElement; text: HTMLElement }) => {
  let shown: { anchor: HTMLElement; by: "hover" | "focus" } | null = null;
  let frame = 0;
  /** 前回反映した文言・ボタンの位置・ツールチップの大きさ */
  let applied = "";
  const stateOf = (anchor: HTMLElement): string => {
    const { left, top, width, height } = anchor.getBoundingClientRect();
    // ツールチップの大きさは、Web フォントの読み込みが終わると変わる
    const size = layer.getBoundingClientRect();
    return JSON.stringify([labelOf(anchor), left, top, width, height, size.width, size.height]);
  };
  const apply = (anchor: HTMLElement): void => {
    text.textContent = labelOf(anchor);
    applied = stateOf(anchor);
    placeTooltip({ layer, anchor });
  };
  const hide = (): void => {
    if (shown === null) return;
    shown = null;
    cancelAnimationFrame(frame);
    layer.removeAttribute("data-escape");
    layer.hidePopover();
  };
  // 要素の移動を通知するイベントは無いため、表示している間のみ描画ごとに確認する
  const follow = (): void => {
    if (shown === null) return;
    const { anchor } = shown;
    if (labelOf(anchor) === "" || !isExposed({ layer, anchor })) {
      hide();
      return;
    }
    if (stateOf(anchor) !== applied) apply(anchor);
    frame = requestAnimationFrame(follow);
  };
  const show = ({ anchor, by }: { anchor: HTMLElement; by: "hover" | "focus" }): void => {
    hide();
    if (labelOf(anchor) === "") return;
    shown = { anchor, by };
    if (!anchor.matches(ESCAPE_THROUGH)) layer.setAttribute("data-escape", "own");
    text.textContent = labelOf(anchor);
    layer.showPopover();
    apply(anchor);
    frame = requestAnimationFrame(follow);
  };
  return { show, hide, current: () => shown };
};

/** 文書のポインター・フォーカス・キーを受けてツールチップを出し入れし、受け取りを終える関数を返却する */
export const watchTooltips = ({ layer, text }: { layer: HTMLElement; text: HTMLElement }): (() => void) => {
  const display = createDisplay({ layer, text });
  let timer: number | undefined;
  /** ポインターの座標と、乗っている対象 */
  let pointer: Point = { x: 0, y: 0 };
  let hovered: HTMLElement | null = null;
  /** 最後に押したキーが、フォーカスを移すキーか */
  let focusKeyPressed = false;
  /** キーでフォーカスを移した記録が無いため、出さなかった対象 */
  let skipped: HTMLElement | null = null;
  // Esc を押した時点の記録: ポインターの座標・ポインターが乗っていた対象
  let escapedAt: Point | null = null;
  let escapedOn: HTMLElement | null = null;
  const cancelWait = (): void => { window.clearTimeout(timer); };
  const waitToShow = (anchor: HTMLElement): void => {
    cancelWait();
    if (display.current()?.anchor === anchor) return;
    timer = window.setTimeout(() => { display.show({ anchor, by: "hover" }); }, HOVER_DELAY_MS);
  };
  const hasMoved = ({ clientX, clientY }: PointerEvent): boolean => escapedAt === null || escapedAt.x !== clientX || escapedAt.y !== clientY;

  const onKeyRecorded = (event: KeyboardEvent): void => {
    if (isComposing(event)) return;
    skipped = null;
    focusKeyPressed = FOCUS_KEYS.has(event.key);
    if (event.key !== "Escape") return;
    cancelWait();
    escapedAt = pointer;
    escapedOn = hovered;
  };
  const onKeyDown = (event: KeyboardEvent): void => {
    if (event.key !== "Escape" || isComposing(event) || display.current() === null) return;
    if (layer.getAttribute("data-escape") === "own") {
      event.preventDefault();
      event.stopPropagation();
    }
    display.hide();
  };
  const onPointerMove = (event: PointerEvent): void => {
    if (event.pointerType !== "mouse") return;
    const resumed = escapedAt !== null && hasMoved(event);
    pointer = { x: event.clientX, y: event.clientY };
    if (!resumed) return;
    escapedAt = null;
    if (hovered !== null && hovered !== escapedOn && event.buttons === 0) waitToShow(hovered);
  };
  /** 乗っている対象を替え、待ちと、ホバーで出したツールチップを解除する */
  const changeHovered = (anchor: HTMLElement | null): void => {
    hovered = anchor;
    escapedOn = null;
    cancelWait();
    if (display.current()?.by === "hover") display.hide();
  };
  const onPointerOver = (event: PointerEvent): void => {
    if (event.pointerType !== "mouse" || (event.target instanceof Node && layer.contains(event.target))) return;
    const anchor = anchorOf(event.target);
    if (anchor === hovered) return;
    changeHovered(anchor);
    if (anchor !== null && event.buttons === 0 && hasMoved(event)) waitToShow(anchor);
  };
  const onScreenLeave = (event: PointerEvent): void => {
    if (event.pointerType === "mouse") changeHovered(null);
  };
  const onPointerDown = (): void => {
    cancelWait();
    focusKeyPressed = false;
    skipped = null;
    escapedAt = null;
    escapedOn = null;
    display.hide();
  };
  const onFocusIn = (event: FocusEvent): void => {
    const anchor = anchorOf(event.target);
    const visible = anchor?.matches(":focus-visible") === true ? anchor : null;
    skipped = focusKeyPressed ? null : visible;
    if (visible === null || !focusKeyPressed) {
      display.hide();
      return;
    }
    cancelWait();
    display.show({ anchor: visible, by: "focus" });
  };
  // 枠（iframe）の中かブラウザーの操作部で押した Tab は、keydown が届かず keyup のみが届く
  const onKeyUp = (event: KeyboardEvent): void => {
    if (event.key !== "Tab" || skipped === null) return;
    const anchor = skipped;
    skipped = null;
    cancelWait();
    display.show({ anchor, by: "focus" });
  };

  const controller = new AbortController();
  const options = { capture: true, signal: controller.signal };
  // モーダルは window のキャプチャで閉じてフォーカスを戻すため、押したキーは先に記録する
  window.addEventListener("keydown", onKeyRecorded, options);
  document.addEventListener("keydown", onKeyDown, options);
  document.addEventListener("keyup", onKeyUp, options);
  document.addEventListener("pointermove", onPointerMove, options);
  document.addEventListener("pointerover", onPointerOver, options);
  // 画面の外へ出た時は pointerover が発生しない。中の要素の pointerleave を受けないよう、キャプチャにしない
  document.documentElement.addEventListener("pointerleave", onScreenLeave, { signal: controller.signal });
  document.addEventListener("pointerdown", onPointerDown, options);
  document.addEventListener("focusin", onFocusIn, options);
  document.addEventListener("focusout", display.hide, options);
  return () => {
    controller.abort();
    cancelWait();
    display.hide();
  };
};
