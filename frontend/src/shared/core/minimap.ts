// 差分のミニマップの計算と操作
import { RANGE_DIFF_CLASS } from "@/shared/core/body-links";
import { NO_VALUE, PRESS_SLOP_PX } from "@/shared/core/format";
import { h } from "@/shared/core/dom-parts";
import { watchFonts } from "@/shared/core/font-load";

/** マーカーの種類（追加した・削除した・変わった） */
type MinimapKind = "add" | "del" | "chg";

/** バーに並べる 1 つのマーカーが指す箇所。`first`・`last` はマーカーが指す範囲の先頭と末尾の要素 */
type MinimapTarget = {
  kind: MinimapKind;
  first: Element;
  last: Element;
  /** HTML の本文の枠の中の箇所のとき、その枠 */
  frame: HTMLIFrameElement | null;
};

/** マーカーが指す箇所の、本文の中身の上端からの位置と高さ（px） */
type MinimapExtent = { top: number; size: number };

/** バーの中のマーカーの始まりと長さ（px） */
type MinimapMark = { start: number; size: number };

/** 差分のミニマップの引数 */
type DiffMinimapFrameProps = {
  /** 本文のスクロール領域を包む枠 */
  frame: HTMLElement;
  /** 本文のスクロール領域 */
  body: HTMLElement;
};

/** マーカーのバーの向きの最小の長さ（px）。押せる的を保つ */
const MINIMAP_MARK_MIN_PX = 12;

/** マーカーがバーに収まらないほど多いときに縮める、最小の長さの下限（px） */
const MINIMAP_MARK_FLOOR_PX = 4;

/** 重なるマーカーをずらすときに空ける間（px） */
const MINIMAP_MARK_GAP_PX = 2;

/** マーカーを押したとき、その箇所の上端を配置する本文のスクロール領域の高さに対する割合 */
const MINIMAP_JUMP_RATIO = 0.25;

/** 飛んだ箇所に枠を付けておくミリ秒 */
const MINIMAP_HIT_MS = 1600;

/** マーカーの種類 → 読み上げの名前と `title` の頭 */
const MINIMAP_KIND_NAME: Record<MinimapKind, string> = {
  add: "追加した箇所",
  del: "削除した箇所",
  chg: "変わった箇所",
};

/** mdmark が比較元の Markdown の色分けで付ける差分のブロック */
const MDMARK_DIFF_BLOCK = ".mdmark-diff-block";

/** マーカーにする要素（キーの差分の行・mdmark の差分のブロック・図の差分のブロック・Raw の行・埋め込んだ HTML の範囲の差分） */
const MINIMAP_TARGET_SELECTOR = [
  ".df-kv",
  `.md ${MDMARK_DIFF_BLOCK}`,
  ".diagram.df-changed",
  ".diagram.df-frame",
  ".df-raw .df-line.df-add",
  ".df-raw .df-line.df-del",
  `.${RANGE_DIFF_CLASS}`,
].join(", ");

/** 要素が見えているか（畳んだ Raw などは矩形を持たない） */
export const isRendered = (element: Element): boolean => {
  return element.getClientRects().length > 0;
};

/** 前に無かったキーの差分の行か（前の値が「（なし）」） */
const isNewKey = (row: Element): boolean => {
  const was = row.querySelector("del.df-was");
  if (was === null) return false;
  // 読み上げだけに残した「前の値: 」は除く
  const text = [...was.childNodes]
    .filter((node) => !(node instanceof Element && node.matches(".sr-only, .mantine-VisuallyHidden-root")))
    .map((node) => node.textContent ?? "")
    .join("")
    .trim();
  return text === NO_VALUE;
};

/** マーカーにする要素の種類 */
const minimapKindOf = (element: Element): MinimapKind => {
  if (element.matches(`.diagram, .${RANGE_DIFF_CLASS}`)) return "chg";
  if (element.matches(".df-kv")) return isNewKey(element) ? "add" : "chg";
  return element.matches('.df-del, [data-kind="del"]') ? "del" : "add";
};

/** 本文のスクロール領域の中の差分のマーカーを、文書の順にミニマップのマーカーにまとめて返却する */
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
const minimapTargets = (body: HTMLElement): MinimapTarget[] => {
  const found: MinimapTarget[] = [];
  for (const element of body.querySelectorAll(MINIMAP_TARGET_SELECTOR)) {
    // 見えていないマーカーと、Raw を出している図の枠（Raw の行を並べる）は飛ばす。Raw を畳んだ図は枠をマーカーにする
    if (!isRendered(element)) continue;
    if (element.matches(".diagram") && [...element.querySelectorAll(".df-raw")].some(isRendered)) continue;
    // 埋め込んだ HTML の範囲の差分は、中の Raw の行を取得せず、範囲の差分の高さにマーカーを 1 つ配置する
    if (element.matches(".df-line") && element.closest(`.${RANGE_DIFF_CLASS}`) !== null) continue;
    const kind = minimapKindOf(element);
    const previous = found.at(-1);
    const follows = previous !== undefined && previous.frame === null && previous.last.nextElementSibling === element;
    if (previous !== undefined && follows && previous.kind === "del" && kind === "add" && element.matches(MDMARK_DIFF_BLOCK) && previous.last.matches(MDMARK_DIFF_BLOCK)) {
      // 削除した塊のすぐ後ろの追加した塊: 書き換えた箇所
      previous.kind = "chg";
      previous.last = element;
    } else if (previous !== undefined && follows && previous.kind === kind && !element.matches(`.${RANGE_DIFF_CLASS}`)) {
      // 続く同じ種類の塊・行
      previous.last = element;
    } else {
      found.push({ kind, first: element, last: element, frame: null });
    }
  }
  // HTML の本文の枠の中のマーカー
  for (const frame of body.querySelectorAll<HTMLIFrameElement>("iframe.html-frame")) {
    if (!isRendered(frame)) continue;
    for (const element of frame.contentDocument?.querySelectorAll("[data-df]") ?? []) {
      found.push({ kind: element.getAttribute("data-df") === "add" ? "add" : "chg", first: element, last: element, frame });
    }
  }
  return found;
};

/** マーカーが指す箇所の、本文の中身の上端からの位置と高さ */
const minimapExtent = ({ body, target }: { body: HTMLElement; target: MinimapTarget }): MinimapExtent => {
  const base = body.getBoundingClientRect().top - body.scrollTop;
  // 枠の中の要素の位置は枠の上端から測るため、枠の上端を追加する
  const shift = target.frame === null ? 0 : target.frame.getBoundingClientRect().top;
  const top = target.first.getBoundingClientRect().top + shift - base;
  const bottom = target.last.getBoundingClientRect().bottom + shift - base;
  return { top, size: bottom - top };
};

/** マーカーの本文の中の位置と高さから、バーの中のマーカーの始まりと長さを決める。位置と長さは本文の全体の高さに対する割合で配置し、最小の長さと重なりを修正する */
const minimapLayout = ({ extents, total, length }: { extents: MinimapExtent[]; total: number; length: number }): MinimapMark[] => {
  // マーカーが多いときは最小の長さを詰める
  const min = Math.max(MINIMAP_MARK_FLOOR_PX, Math.min(MINIMAP_MARK_MIN_PX, Math.floor(length / Math.max(extents.length, 1)) - MINIMAP_MARK_GAP_PX));
  const placed: MinimapMark[] = [];
  let end = 0;
  for (const extent of extents) {
    const size = Math.max(min, (extent.size / total) * length);
    const start = Math.max((extent.top / total) * length, end);
    placed.push({ start, size });
    end = start + size + MINIMAP_MARK_GAP_PX;
  }
  // バーの末尾を出たマーカーは、後ろから前へ詰める
  let limit = length;
  for (const mark of [...placed].reverse()) {
    mark.start = Math.max(0, Math.min(mark.start, limit - mark.size));
    limit = mark.start - MINIMAP_MARK_GAP_PX;
  }
  return placed;
};

/** マーカーの箇所まで本文をスクロールし、その箇所を少しの間だけ枠で示す（履歴にもハッシュにも触れない） */
const jumpToTarget = ({ body, target }: { body: HTMLElement; target: MinimapTarget }): void => {
  const { top } = minimapExtent({ body, target });
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  body.scrollTo({ top: Math.max(0, top - body.clientHeight * MINIMAP_JUMP_RATIO), behavior: reduce ? "auto" : "smooth" });
  // 枠の中の要素には枠の外部のスタイルが該当しないため、示すのは枠の外部の箇所だけ
  if (target.frame !== null) return;
  const hits: Element[] = [];
  for (let element: Element | null = target.first; element !== null; element = element.nextElementSibling) {
    hits.push(element);
    if (element === target.last) break;
  }
  for (const element of hits) element.classList.add("df-map-hit");
  window.setTimeout(() => { hits.forEach((element) => { element.classList.remove("df-map-hit"); }); }, MINIMAP_HIT_MS);
};

/** バーのマウスの操作。押したまま上下に動かすと本文をスクロールバーと同じようにスクロールし、マーカーの無い所を押すとその位置まで本文をすぐスクロールする */
const bindMinimapPointer = ({ map, view, body }: { map: HTMLElement; view: HTMLElement; body: HTMLElement }): { justDragged: () => boolean } => {
  let drag: { id: number; startY: number; grab: number } | null = null;
  let dragged = false;
  /** ドラッグの間の指の位置に、見えている範囲の面が来るまで本文をスクロールする */
  const dragTo = (clientY: number): void => {
    if (drag === null) return;
    const rect = map.getBoundingClientRect();
    body.scrollTop = ((clientY - rect.top - drag.grab) / rect.height) * body.scrollHeight;
  };
  /** ドラッグを終える（離した・取り消された・押していない動きを受けた） */
  const endDrag = (event: PointerEvent): void => {
    if (drag === null || event.pointerId !== drag.id) return;
    drag = null;
    map.classList.remove("is-dragging");
    document.body.classList.remove("df-map-dragging");
    // 離した直後の click までマーカーを押した扱いにしないよう、次のコマで戻す
    requestAnimationFrame(() => {
      dragged = false;
    });
  };
  map.addEventListener("pointerdown", (event) => {
    // マウスの左ボタンだけ（タッチの端末ではドラッグしない）。本文がスクロールできないときは何もしない
    if (event.pointerType !== "mouse" || event.button !== 0 || view.hidden) return;
    const face = view.getBoundingClientRect();
    const inside = event.clientY >= face.top && event.clientY <= face.bottom;
    // 面の中を押したときはつかんだ位置を保ち、外を押したときは面の中央を押した所に合わせる
    drag = { id: event.pointerId, startY: event.clientY, grab: inside ? event.clientY - face.top : face.height / 2 };
    dragged = false;
  });
  map.addEventListener("pointermove", (event) => {
    if (drag === null || event.pointerId !== drag.id) return;
    // ボタンを押していない動き（バーの外で離して pointerup が届かなかった）は、ドラッグを終えてスクロールしない
    if ((event.buttons & 1) === 0) {
      endDrag(event);
      return;
    }
    // 押した位置から少し動くまでは、マーカーを押しただけとして扱う
    if (!dragged && Math.abs(event.clientY - drag.startY) <= PRESS_SLOP_PX) return;
    if (!dragged) {
      dragged = true;
      map.setPointerCapture(event.pointerId);
      map.classList.add("is-dragging");
      document.body.classList.add("df-map-dragging");
    }
    dragTo(event.clientY);
  });
  map.addEventListener("pointerup", endDrag);
  map.addEventListener("pointercancel", endDrag);
  // ドラッグの間にバーが文書から削除されたときも、ドラッグの見た目を戻す
  map.addEventListener("lostpointercapture", endDrag);
  // マーカーの無い所を動かさずに押して離すと、押した位置に見えている範囲の面の中央を合わせるまで本文をすぐスクロールする（タッチの端末も同じ）
  map.addEventListener("click", (event) => {
    if (dragged || view.hidden || (event.target as Element).closest(".df-map-m") !== null) return;
    const rect = map.getBoundingClientRect();
    body.scrollTop = ((event.clientY - rect.top) / rect.height) * body.scrollHeight - body.clientHeight / 2;
  });
  return { justDragged: () => dragged };
};

/** 枠にバーを追加して本文を見張り、片付ける関数を返却する。バーはマーカーがあるときだけ出す */
export const attachMinimap = ({ frame, body }: DiffMinimapFrameProps): () => void => {
  // 見えている範囲の面
  const view = h({ tag: "span", attrs: { class: "df-map-view", "aria-hidden": "true" } });
  const map = h({
    tag: "div",
    attrs: { class: "df-map", role: "toolbar", "aria-orientation": "vertical", "aria-label": "変わった箇所", hidden: true },
    children: [view],
  });
  const pointer = bindMinimapPointer({ map, view, body });
  let targets: MinimapTarget[] = [];
  // タブの止まりにするマーカー（最後に選んだマーカー）
  let current = 0;

  /** 見えている範囲の面を、本文のスクロール位置に合わせて配置する */
  const placeView = (): void => {
    const scrollable = body.scrollHeight > body.clientHeight;
    view.hidden = !scrollable;
    if (!scrollable) return;
    view.style.top = `${String((body.scrollTop / body.scrollHeight) * 100)}%`;
    view.style.height = `${String((body.clientHeight / body.scrollHeight) * 100)}%`;
  };

  /** マーカーを再収集して並べ直す。マーカーが無ければバーごと出さない */
  const rebuild = (): void => {
    const focused = map.contains(document.activeElement);
    // 後から追加された子の高さの変化も見張る（同じ要素を重ねて見張っても 1 回だけ数える）
    for (const child of body.children) resized.observe(child);
    targets = minimapTargets(body);
    map.hidden = targets.length === 0;
    frame.classList.toggle("has-map", targets.length > 0);
    if (targets.length === 0) {
      map.replaceChildren(view);
      return;
    }
    current = Math.min(current, targets.length - 1);
    const placed = minimapLayout({
      extents: targets.map((target) => minimapExtent({ body, target })),
      total: body.scrollHeight,
      length: map.clientHeight,
    });
    const marks = targets.map((target, at) => {
      const name = `${MINIMAP_KIND_NAME[target.kind]}（${String(at + 1)} / ${String(targets.length)}）`;
      const { start, size } = placed[at] ?? { start: 0, size: 0 };
      return h({
        tag: "button",
        attrs: {
          class: `df-map-m df-${target.kind}`,
          type: "button",
          "aria-label": name,
          "data-tooltip": name,
          tabindex: at === current ? "0" : "-1",
          style: `top:${String(start)}px;height:${String(size)}px`,
          onclick: () => {
            // ドラッグでスクロールした後に離したマーカーは、飛ばない
            if (pointer.justDragged()) return;
            current = at;
            jumpToTarget({ body, target });
            rebuild();
            map.querySelectorAll<HTMLElement>(".df-map-m")[at]?.focus();
          },
        },
        children: [h({ tag: "i", attrs: { "aria-hidden": "true" } })],
      });
    });
    map.replaceChildren(view, ...marks);
    placeView();
    if (focused) marks[current]?.focus();
  };

  // 上下の矢印と Home / End でマーカーの間を移る
  map.addEventListener("keydown", (event) => {
    const moves: Record<string, number> = { ArrowUp: current - 1, ArrowDown: current + 1, Home: 0, End: targets.length - 1 };
    const next = moves[event.key];
    if (next === undefined || next < 0 || next >= targets.length) return;
    event.preventDefault();
    current = next;
    const marks = [...map.querySelectorAll<HTMLElement>(".df-map-m")];
    marks.forEach((mark, at) => { mark.setAttribute("tabindex", at === current ? "0" : "-1"); });
    marks[current]?.focus();
  });
  frame.append(map);

  // 本文の高さが変わったとき（図の描き終わり・HTML の本文の枠の高さ・Raw の切り替え・パネルの幅・書体の適用）だけ置き直す
  let queued = false;
  const schedule = (): void => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      rebuild();
    });
  };
  const resized = new ResizeObserver(schedule);
  resized.observe(body);
  const mutated = new MutationObserver(schedule);
  mutated.observe(body, { childList: true, subtree: true });
  body.addEventListener("load", schedule, true);
  const stopWatchingFonts = watchFonts(schedule);
  // スクロールするたびに動かすのは、見えている範囲の面だけ
  body.addEventListener("scroll", placeView, { passive: true });
  schedule();
  return () => {
    resized.disconnect();
    mutated.disconnect();
    body.removeEventListener("load", schedule, true);
    stopWatchingFonts();
    body.removeEventListener("scroll", placeView);
    map.remove();
    frame.classList.remove("has-map");
  };
};
