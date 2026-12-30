// HTML の本文の枠。枠の文書に手を入れる
import { findQuoteRange, highlightBlockOf, HTML_LINE_ATTR, htmlLinkAction, htmlSelectionLocation } from "@/shared/core/body-links";
import { frameListenersWork, POLLED_FRAME_SANDBOX, rewriteFrameLinks, watchFrame } from "@/shared/core/frame-polling";
import type { Location } from "@/shared/core/records";
import { h } from "@/shared/core/dom-parts";

/** 枠の中で選んだ範囲 */
export type HtmlFrameSelection = {
  /** 選んだ箇所 */
  loc: Location;
  /** 選択の最初と最後の矩形に枠の位置を追加した、親の画面の座標 */
  rects: { first: DOMRect; last: DOMRect };
};

/** HTML の本文の枠の引数 */
export type HtmlBodyFrameProps = {
  /** 描く HTML。資料の本文は記録の `marked_bodies`（行のマーカーつき）、`html` のコードブロックはその中身をそのまま引き渡す */
  source: string;
  /** 真のとき、枠の中で選んだ文を箇所にして `on.select` で通知する。`html` のコードブロックと配る書き出しでは偽 */
  selectable?: boolean;
  /** 枠の読み上げの名前（iframe の `title`） */
  label?: string;
  /** 差分のマーカーを付ける原文の行。行を含む最も内側の行のマーカーを持つ要素に、追加したは実線、変わったは破線の枠線と背景の色を付ける */
  marks?: { added: number[]; changed: number[] };
  /** 選び終えた・選択を解除した */
  on?: { select?: (selection: HtmlFrameSelection) => void; clear?: () => void };
};

/** 描く前の枠の高さ（px）。描いた後に中身の高さへ伸びる */
const FRAME_INITIAL_HEIGHT = 120;

/** 描き終えた枠が持つ属性（描き終えたかを呼び出し側が確認する） */
const RENDERED_ATTR = "data-rendered";

/** 枠の文書の高さの調整と差分のマーカーを終えたときに、枠の要素へ送信するイベントの名前 */
export const FRAME_READY_EVENT = "mindmap-frame-ready";

/** 本文の枠の中の選択が変わったときに、枠の要素から親の画面の文書へ泡立たせるイベントの名前。`detail` は選んだ範囲（選択を空にしたときは null） */
export const FRAME_SELECTION_EVENT = "mindmap-frame-selection";

/** 差分のマーカーを付けた要素が持つ属性 */
const MARK_ATTR = "data-df";

/** 要素が閉じる元の HTML の行（1 始まり）の属性。サーバーが追加する */
const HTML_LINE_END_ATTR = "data-line-end";

/** 枠の文書の中で、行を含む最も内側の行のマーカーを持つ要素（無ければ null）。要素の範囲は、始まりの行（`data-line`）から末尾の行（`data-line-end`）まで。範囲に行を含む要素のうち、文書の順で最後のもの */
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

/** コメントの一覧から開いたとき、枠の文書の body の中で箇所の範囲の始まりを含む最も内側のブロックをマーカーの色の背景で示し、その要素が見える位置まで本文のスクロール領域をスクロールする。範囲が決まらなければ示さない。戻り値は、示した箇所を元に戻す関数 */
export const highlightFrameQuote = ({ frame, loc }: { frame: HTMLIFrameElement; loc: Location }): (() => void) => {
  let restore = (): void => undefined;
  const show = (): void => {
    const doc = frame.contentDocument;
    const range = doc === null ? null : findQuoteRange({ root: doc.body, loc });
    const hit = range === null ? null : highlightBlockOf(range);
    if (doc === null || hit === null) return;
    const color = getComputedStyle(document.documentElement).getPropertyValue("--mantine-color-hit").trim();
    const style = doc.createElement("style");
    style.textContent = `[data-loc-hit]{background-color:${color} !important;border-radius:2px;box-shadow:0 0 0 2px ${color}}`;
    doc.head.append(style);
    hit.setAttribute("data-loc-hit", "");
    // 要素が本文の領域の中央に来るまでスクロールする（枠の位置に枠の中の要素の位置を追加する）。ルーターは画面を移った描画の後に領域の位置を移る前へ戻すため、その後の描画でスクロールする
    const scroll = requestAnimationFrame(() => {
      const scroller = verticalScroller(frame);
      if (scroller === null) return;
      const offset = frame.getBoundingClientRect().top + hit.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
      scroller.scrollTop += offset - scroller.clientHeight / 2;
    });
    restore = () => {
      cancelAnimationFrame(scroll);
      style.remove();
      hit.removeAttribute("data-loc-hit");
    };
  };
  // 描き終わっていれば今、そうでなければ描き終えてから
  if (frame.hasAttribute(RENDERED_ATTR)) show();
  else frame.addEventListener(FRAME_READY_EVENT, show, { once: true });
  return () => {
    frame.removeEventListener(FRAME_READY_EVENT, show);
    restore();
  };
};

/** 描いた結果の上で、追加した行・変わった行を含む要素に枠と背景の色のマーカーを付ける（色は画面の差分の色を枠の文書へコピーする） */
const paintMarks = ({ doc, marks }: { doc: Document; marks: { added: number[]; changed: number[] } }): void => {
  const css = getComputedStyle(document.documentElement);
  const color = (name: string): string => css.getPropertyValue(name).trim();
  const style = doc.createElement("style");
  style.textContent =
    `[${MARK_ATTR}="add"]{outline:2px solid ${color("--mantine-color-df-add")} !important;outline-offset:2px;background-color:${color("--mantine-color-df-add-bg")} !important}` +
    `[${MARK_ATTR}="chg"]{outline:2px dashed ${color("--mantine-color-df-chg")} !important;outline-offset:2px;background-color:${color("--mantine-color-df-chg-bg")} !important}`;
  doc.head.append(style);
  for (const [mark, lines] of [
    ["add", marks.added],
    ["chg", marks.changed],
  ] as const) {
    for (const line of lines) innermostAt({ doc, line })?.setAttribute(MARK_ATTR, mark);
  }
};

/** 枠の文書で選んでいる範囲を、親の画面の座標の矩形つきの選択にする（空の選択・行のマーカーの外は null） */
const frameSelection = (frame: HTMLIFrameElement): HtmlFrameSelection | null => {
  const selection = frame.contentWindow?.getSelection() ?? null;
  if (selection === null || selection.rangeCount === 0 || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  const location = htmlSelectionLocation(range);
  const rects = range.getClientRects();
  const first = rects[0];
  const last = rects[rects.length - 1];
  if (location === null) return null;
  if (first === undefined || last === undefined) return null;
  const outer = frame.getBoundingClientRect();
  const shift = (rect: DOMRect): DOMRect =>
    new DOMRect(rect.left + outer.left + frame.clientLeft, rect.top + outer.top + frame.clientTop, rect.width, rect.height);
  return { loc: location, rects: { first: shift(first), last: shift(last) } };
};

/** 枠から親をたどって最初に該当する、縦にスクロールできる要素（計算した `overflow-y` が `auto` か `scroll`）。無ければ null */
const verticalScroller = (frame: HTMLIFrameElement): HTMLElement | null => {
  for (let element = frame.parentElement; element !== null; element = element.parentElement) {
    const overflowY = getComputedStyle(element).overflowY;
    if (overflowY === "auto" || overflowY === "scroll") return element;
  }
  return null;
};

/** 本文のスクロール領域を、枠の中の `id` の要素の上端が領域の上端に来る位置までスクロールする（要素か領域が無ければスクロールしない） */
const scrollToAnchor = ({ frame, id }: { frame: HTMLIFrameElement; id: string }): void => {
  const target = frame.contentDocument?.getElementById(id) ?? null;
  const scroller = verticalScroller(frame);
  if (target === null || scroller === null) return;
  // 枠の位置に枠の中の要素の位置を追加して、領域の上端からの距離を求める
  const offset = frame.getBoundingClientRect().top + frame.clientTop + target.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
  scroller.scrollTop += offset;
};

/** 枠の文書の `click`・`auxclick`（中ボタン）を受け、リンクの押下を枠の中で移らせず、`htmlLinkAction` の決めたとおりに開く・スクロールする */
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
    // 選んだ直後は開かずスクロールしない。キーボードからの `click`（`detail` が 0）は選択の有無によらず扱う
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

/** `srcdoc` を指定した枠の文書の URL（作成した直後の空の文書は `about:blank`） */
const SRCDOC_URL = "about:srcdoc";

/** 枠が大きさを持った後、画像などの応答を待たずに `srcdoc` の文書を取得して 1 回だけ `onDocument` に指定する。`isDone` は処理した文書か */
const watchDocument = ({ frame, isDone, onDocument }: { frame: HTMLIFrameElement; isDone: (doc: Document) => boolean; onDocument: (doc: Document) => void }): void => {
  let polling = false;
  const pending = (): Document | null => {
    const doc = frame.contentDocument;
    return doc !== null && doc.URL === SRCDOC_URL && !isDone(doc) ? doc : null;
  };
  /** 今の文書を処理したか（空の文書の間は偽） */
  const settled = (): boolean => frame.contentDocument !== null && isDone(frame.contentDocument);
  const poll = (): void => {
    // 枠を削除したか、`load` が先に処理した
    if (!frame.isConnected || settled()) {
      polling = false;
      return;
    }
    const doc = pending();
    if (doc === null) {
      requestAnimationFrame(poll);
      return;
    }
    polling = false;
    onDocument(doc);
  };
  new ResizeObserver((entries) => {
    const sized = entries.some(({ contentRect }) => contentRect.width > 0 && contentRect.height > 0);
    if (!sized || polling || settled()) return;
    polling = true;
    requestAnimationFrame(poll);
  }).observe(frame);
};

/** HTML の本文の枠。スクリプトを動かさず（sandbox に `allow-scripts` を付けない）、高さを描いた中身に合わせる。画像などの応答を待たずに枠の文書を処理する */
export const htmlFrameElement = ({ source, selectable = true, label = "本文（HTML）", marks, on }: HtmlBodyFrameProps): HTMLIFrameElement => {
  // 親の画面の受け手が動かないブラウザーでは、リンクの属性を書き換えて描き、枠の文書を描画ごとに参照する
  const listening = frameListenersWork();
  const frame = h({
    tag: "iframe",
    attrs: {
      class: "html-frame",
      sandbox: listening ? "allow-same-origin" : POLLED_FRAME_SANDBOX,
      title: label,
      style: `height:${String(FRAME_INITIAL_HEIGHT)}px`,
    },
  }) as HTMLIFrameElement;
  // リンクの受け手を登録した文書と、残る処理を終えた文書（どちらも文書 1 つに 1 回だけ実行する）
  const linked = new WeakSet<Document>();
  const finished = new WeakSet<Document>();
  // 選び終えた（空でない選択）・選択を解除した（空になった）を通知する
  let selected = false;
  const report = (): void => {
    if (!selectable) return;
    const selection = frameSelection(frame);
    if (selection !== null) {
      selected = true;
      on?.select?.(selection);
    } else if (selected) {
      selected = false;
      on?.clear?.();
    }
  };
  /** 枠の文書の選択の変化を受ける */
  const watchSelection = (doc: Document): void => {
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
  };
  const finish = (doc: Document): void => {
    if (finished.has(doc)) return;
    finished.add(doc);
    frame.setAttribute(RENDERED_ATTR, "");
    // 高さを描いた中身に合わせる（中身が変わっても追う）。測る間だけ枠の高さを 0 にし（本文が `100%`・`vh` で枠の高さを基準にしても、枠が伸び続けない）、ルート要素の `scrollHeight` に枠の線の分を追加する。枠の中に縦のスクロールのバーを出さない
    const root = doc.documentElement;
    root.style.overflowY = "hidden";
    const fit = (): void => {
      // 測る間に本文が低くなってスクロール領域の位置が変わるため、測る前の位置へ戻す
      const scroller = verticalScroller(frame);
      const top = scroller?.scrollTop ?? 0;
      frame.style.height = "0px";
      frame.style.height = `${String(root.scrollHeight + frame.offsetHeight - frame.clientHeight)}px`;
      if (scroller !== null) scroller.scrollTop = top;
    };
    if (!listening) watchFrame({ frame, doc, onAnchor: (id) => { scrollToAnchor({ frame, id }); }, onSelectionEnd: report });
    if (marks !== undefined) paintMarks({ doc, marks });
    // `ResizeObserver` の通知は後から届くため、`FRAME_READY_EVENT` の前に 1 回合わせる
    fit();
    new ResizeObserver(fit).observe(root);
    if (listening) watchSelection(doc);
    frame.dispatchEvent(new Event(FRAME_READY_EVENT));
  };
  /** 解析を終えた後に残る処理を実行する */
  const finishAfterParse = (doc: Document): void => {
    if (listening) {
      doc.addEventListener("DOMContentLoaded", () => { finish(doc); }, { once: true });
      return;
    }
    const wait = (): void => {
      if (!frame.isConnected || frame.contentDocument !== doc) return;
      if (doc.readyState === "loading") requestAnimationFrame(wait);
      else finish(doc);
    };
    requestAnimationFrame(wait);
  };
  /** 文書にリンクの受け手を登録し、残る処理を実行する。`loaded` が偽で文書を読み込んでいる間は、読み込みを終えてから実行する */
  const process = ({ doc, loaded }: { doc: Document; loaded: boolean }): void => {
    if (!linked.has(doc)) {
      linked.add(doc);
      if (listening) bindLinks({ frame, doc });
    }
    if (loaded || doc.readyState !== "loading") finish(doc);
    else finishAfterParse(doc);
  };
  // `load` は画像の読み込みを待つため、描画ごとに枠の文書を参照し、読み込みの途中でリンクの受け手を登録する
  // 応答しない画像を持つ本文の実測では、Chromium は約 15 ミリ秒、WebKit は約 24 ミリ秒で文書を取得でき、Chromium の `load` は 6 秒後だった
  watchDocument({ frame, isDone: (doc) => linked.has(doc), onDocument: (doc) => { process({ doc, loaded: false }); } });
  // 大きさを持たないまま読み込みを終えた枠・移して再度読み込んだ枠の、残る処理を実行する
  frame.addEventListener("load", () => {
    if (frame.contentDocument !== null) process({ doc: frame.contentDocument, loaded: true });
  });
  frame.srcdoc = listening ? source : rewriteFrameLinks(source);
  return frame;
};
