// HTML の本文のブロック。枠の文書に手を入れる
import { HTML_LINE_ATTR, htmlLinkAction, htmlSelectionLocation } from "@/shared/core/body-links";
import { h } from "@/shared/core/dom-parts";

/** 枠の中で選んだ範囲（行は元の HTML の 1 始まりの行） */
export type HtmlFrameSelection = {
  start: number;
  end: number;
  /** 選んだ描いた文 */
  text: string;
  /** 選択の最初と最後の矩形に枠の位置を追加した、親の画面の座標 */
  rects: { first: DOMRect; last: DOMRect };
};

/** HTML の本文のブロックの引数 */
export type HtmlBodyFrameProps = {
  /** 描く HTML。資料の本文は記録の `marked_bodies`（行のマーカーつき）、`html` のコードブロックはその中身をそのまま引き渡す */
  source: string;
  /** 真のとき、枠の中で選んだ文を行の範囲にして `on.select` で通知する。`html` のコードブロックと配る書き出しでは偽 */
  selectable?: boolean;
  /** 枠の読み上げの名前（iframe の `title`） */
  label?: string;
  /** 差分のマーカーを付ける原文の行。行を含む最も内側の行のマーカーを持つ要素に、追加したは実線、変わったは破線のブロックと背景の色を付ける */
  marks?: { added: number[]; changed: number[] };
  /** 選び終えた・選びを除外した */
  on?: { select?: (selection: HtmlFrameSelection) => void; clear?: () => void };
};

/** 描く前のブロックの高さ（px）。描いた後に中身の高さへ伸びる */
const FRAME_INITIAL_HEIGHT = 120;

/** 描き終えた枠が持つ属性（描き終えたかを呼び出し側が確認する） */
const RENDERED_ATTR = "data-rendered";

/** 差分のマーカーを付けた要素が持つ属性 */
const MARK_ATTR = "data-df";

/** 要素が閉じる元の HTML の行（1 始まり）の属性。サーバーが追加する */
const HTML_LINE_END_ATTR = "data-line-end";

/** 行のマーカー（` data-line="n"`・` data-line-end="n"`）を除外して、原文に戻す */
const withoutHtmlLineMarks = (marked: string): string => {
  return marked.replace(/ data-line(?:-end)?="\d+"/g, "");
};

/** 枠の文書の中で、行を含む最も内側の行のマーカーを持つ要素（無ければ null）。要素の範囲は、始まりの行（`data-line`）から終了の行（`data-line-end`）まで。範囲に行を含む要素のうち、文書の順で最後のもの */
const innermostAt = ({ doc, line }: { doc: Document; line: number }): Element | null => {
  let found: Element | null = null;
  for (const element of doc.body.querySelectorAll(`[${HTML_LINE_ATTR}]`)) {
    // 文書の順で始まりの行は小さい順に並ぶので、行より後に始まる要素に着いたら終える
    if (Number(element.getAttribute(HTML_LINE_ATTR)) > line) break;
    // 行より前に閉じた要素は、行を含まない
    if (Number(element.getAttribute(HTML_LINE_END_ATTR)) >= line) found = element;
  }
  return found;
};

/** コメントの一覧から開いたとき、枠の中でその行を含む最も内側の行のマーカーを持つ要素をマーカーの色の背景で示し、その要素が見える位置まで `scroller` を送信する。枠を描いた後に呼ぶ */
export const highlightFrameLine = ({ frame, line, scroller }: { frame: HTMLIFrameElement; line: number; scroller: HTMLElement | null }): void => {
  const show = (): void => {
    const doc = frame.contentDocument;
    const hit = doc === null ? null : innermostAt({ doc, line });
    if (doc === null || hit === null) return;
    const color = getComputedStyle(document.documentElement).getPropertyValue("--hit").trim();
    const style = doc.createElement("style");
    style.textContent = `[data-loc-hit]{background-color:${color} !important;border-radius:2px;box-shadow:0 0 0 2px ${color}}`;
    doc.head.append(style);
    hit.setAttribute("data-loc-hit", "");
    // 要素が本文の領域の中央に来るまで送信する（枠の位置に枠の中の要素の位置を追加する）
    if (scroller === null) return;
    const offset = frame.getBoundingClientRect().top + hit.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
    scroller.scrollTop += offset - scroller.clientHeight / 2;
  };
  // 描き終わっていれば今、そうでなければ描き終えてから
  if (frame.hasAttribute(RENDERED_ATTR)) show();
  else frame.addEventListener("load", show, { once: true });
};

/** 描いた結果の上で、追加した行・変わった行を含む要素に枠と背景の色のマーカーを付ける（色は画面の差分の色を枠の文書へコピーする） */
const paintMarks = ({ doc, marks }: { doc: Document; marks: { added: number[]; changed: number[] } }): void => {
  const css = getComputedStyle(document.documentElement);
  const color = (name: string): string => css.getPropertyValue(name).trim();
  const style = doc.createElement("style");
  style.textContent =
    `[${MARK_ATTR}="add"]{outline:2px solid ${color("--df-add")} !important;outline-offset:2px;background-color:${color("--df-add-bg")} !important}` +
    `[${MARK_ATTR}="chg"]{outline:2px dashed ${color("--df-chg")} !important;outline-offset:2px;background-color:${color("--df-chg-bg")} !important}`;
  doc.head.append(style);
  for (const [mark, lines] of [
    ["add", marks.added],
    ["chg", marks.changed],
  ] as const) {
    for (const line of lines) innermostAt({ doc, line })?.setAttribute(MARK_ATTR, mark);
  }
};

/** 枠の文書で選んでいる範囲を、親の画面の座標の矩形つきの選択にする（空の選択・行のマーカーの外は null） */
const frameSelection = ({ frame, original }: { frame: HTMLIFrameElement; original: string }): HtmlFrameSelection | null => {
  const selection = frame.contentWindow?.getSelection() ?? null;
  if (selection === null || selection.rangeCount === 0 || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  const location = htmlSelectionLocation(range, original);
  const rects = range.getClientRects();
  const first = rects[0];
  const last = rects[rects.length - 1];
  if (location === null || location.start === undefined || location.end === undefined) return null;
  if (first === undefined || last === undefined) return null;
  const outer = frame.getBoundingClientRect();
  const shift = (rect: DOMRect): DOMRect =>
    new DOMRect(rect.left + outer.left + frame.clientLeft, rect.top + outer.top + frame.clientTop, rect.width, rect.height);
  return { start: location.start, end: location.end, text: location.text, rects: { first: shift(first), last: shift(last) } };
};

/** 枠から親をたどって最初に該当する、縦にスクロールできる要素（計算した `overflow-y` が `auto` か `scroll`）。無ければ null */
const verticalScroller = (frame: HTMLIFrameElement): HTMLElement | null => {
  for (let element = frame.parentElement; element !== null; element = element.parentElement) {
    const overflowY = getComputedStyle(element).overflowY;
    if (overflowY === "auto" || overflowY === "scroll") return element;
  }
  return null;
};

/** 本文のスクロール領域を、枠の中の `id` の要素の上端が領域の上端に来る位置まで送信する（要素か領域が無ければ送信しない） */
const scrollToAnchor = ({ frame, id }: { frame: HTMLIFrameElement; id: string }): void => {
  const target = frame.contentDocument?.getElementById(id) ?? null;
  const scroller = verticalScroller(frame);
  if (target === null || scroller === null) return;
  // 枠の位置に枠の中の要素の位置を追加して、領域の上端からの距離を求める
  const offset = frame.getBoundingClientRect().top + frame.clientTop + target.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
  scroller.scrollTop += offset;
};

/** 枠の文書の `click`・`auxclick`（中ボタン）を受け、リンクの押下を枠の中で移らせず、`htmlLinkAction` の決めたとおりに開く・送信する */
const bindLinks = ({ frame, doc }: { frame: HTMLIFrameElement; doc: Document }): void => {
  const view = doc.defaultView;
  if (view === null) return;
  // ポインターを押してから離すまでの間に選択が変わったか（リンクの文をなぞって選んだ直後の `click` を見分ける）
  let pressed = false;
  let selectionChanged = false;
  doc.addEventListener("pointerdown", () => {
    pressed = true;
    selectionChanged = false;
  });
  doc.addEventListener("pointerup", () => {
    pressed = false;
  });
  doc.addEventListener("selectionchange", () => {
    if (pressed) selectionChanged = true;
  });
  const onPress = (event: MouseEvent): void => {
    // 枠の文書の要素は枠の文書の `Element` で見分ける（親の画面の `Element` とは別物）
    if (!(event.target instanceof view.Element)) return;
    // 押された要素から最も近い `href` を持つリンク
    const link = event.target.closest("a[href], area[href]");
    if (link === null) return;
    // 枠の中では移らない
    event.preventDefault();
    // 選んだ直後は開かず送信しない。キーボードからの `click`（`detail` が 0）は選択の有無によらず扱う
    const selection = view.getSelection();
    if (selectionChanged && event.detail > 0 && selection !== null && !selection.isCollapsed) return;
    const action = htmlLinkAction(link.getAttribute("href") ?? "");
    if (action.kind === "open") window.open(action.url, "_blank", "noopener,noreferrer");
    else if (action.kind === "anchor") scrollToAnchor({ frame, id: action.id });
  };
  doc.addEventListener("click", onPress);
  // 中ボタン以外の `auxclick`（右ボタンなど）はリンクの押下として扱わない
  doc.addEventListener("auxclick", (event) => {
    if (event.button === 1) onPress(event);
  });
};

/** HTML の本文のブロック。スクリプトを動かさず（sandbox に `allow-scripts` を付けない）、高さを描いた中身に合わせる */
export const htmlFrameElement = ({ source, selectable = true, label = "本文（HTML）", marks, on }: HtmlBodyFrameProps): HTMLIFrameElement => {
  const frame = h({
    tag: "iframe",
    attrs: {
      class: "html-frame",
      sandbox: "allow-same-origin",
      title: label,
      style: `height:${FRAME_INITIAL_HEIGHT}px`,
    },
  }) as HTMLIFrameElement;
  const original = selectable ? withoutHtmlLineMarks(source) : source;
  frame.addEventListener("load", () => {
    const doc = frame.contentDocument;
    if (doc === null) return;
    frame.setAttribute(RENDERED_ATTR, "");
    // 高さを描いた中身に合わせる（中身が変わっても追う）。測る間だけ枠の高さを 0 にし（本文が `100%`・`vh` で枠の高さを基準にしても、枠が伸び続けない）、ルート要素の `scrollHeight` に枠の線の分を追加する。枠の中に縦のスクロールのバーを出さない
    const root = doc.documentElement;
    root.style.overflowY = "hidden";
    new ResizeObserver(() => {
      frame.style.height = "0px";
      frame.style.height = `${root.scrollHeight + frame.offsetHeight - frame.clientHeight}px`;
    }).observe(root);
    if (marks !== undefined) paintMarks({ doc, marks });
    bindLinks({ frame, doc });
    if (!selectable) return;
    // 選び終えた（空でない選択）・選びを除外した（空になった）を通知する
    let selected = false;
    const report = (): void => {
      const selection = frameSelection({ frame, original });
      if (selection !== null) {
        selected = true;
        on?.select?.(selection);
      } else if (selected) {
        selected = false;
        on?.clear?.();
      }
    };
    // ポインターを押している間は通知せず、選び終えてから通知する（起点が選択の途中で出ない）
    let held = false;
    doc.addEventListener("pointerdown", () => {
      held = true;
    });
    doc.addEventListener("pointerup", () => {
      held = false;
      report();
    });
    doc.addEventListener("selectionchange", () => {
      if (!held) report();
    });
  });
  frame.srcdoc = source;
  return frame;
};
