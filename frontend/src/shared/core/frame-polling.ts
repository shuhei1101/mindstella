// 親の画面が枠の文書に追加した受け手を実行しないブラウザー（WebKit）で、スクリプトを動かさない枠のリンクと選択を扱う処理
import { htmlLinkAction } from "@/shared/core/body-links";

/** 受け手が動かないブラウザーの枠の `sandbox`。リンクを新規のタブで開くための許可を持ち、`allow-scripts` は付けない */
export const POLLED_FRAME_SANDBOX = "allow-same-origin allow-popups allow-popups-to-escape-sandbox";

/** `href` を除去した `#` のリンクが、移動先の `id` を持つ属性 */
export const FRAME_ANCHOR_ATTR = "data-frame-anchor";

/** 受け手が動くかを確認するために送信するイベントの名前 */
const PROBE_EVENT = "mindmap-frame-probe";

const XLINK_NS = "http://www.w3.org/1999/xlink";
const SVG_NS = "http://www.w3.org/2000/svg";

/** 判定した結果（判定する前は null） */
let listenersWork: boolean | null = null;

/** 親の画面が枠の文書に追加した受け手を、このブラウザーが実行するか。ページを開いている間に 1 回のみ判定する */
export const frameListenersWork = (): boolean => {
  if (listenersWork !== null) return listenersWork;
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-same-origin");
  frame.style.display = "none";
  document.body.append(frame);
  const doc = frame.contentDocument;
  let called = doc === null;
  doc?.addEventListener(PROBE_EVENT, () => {
    called = true;
  });
  doc?.dispatchEvent(new Event(PROBE_EVENT));
  frame.remove();
  listenersWork = called;
  return called;
};

/** リンクの移動先（SVG の `xlink:href` を含む） */
const hrefOf = (link: Element): string | null => link.getAttribute("href") ?? link.getAttributeNS(XLINK_NS, "href");

const removeHref = (link: Element): void => {
  link.removeAttribute("href");
  link.removeAttributeNS(XLINK_NS, "href");
};

/** リンク 1 つの属性を、`htmlLinkAction` の決めた扱いに書き換える */
const rewriteLink = ({ link, href }: { link: Element; href: string }): void => {
  const action = htmlLinkAction(href);
  removeHref(link);
  if (action.kind === "none") return;
  if (action.kind === "anchor") {
    link.removeAttribute("target");
    link.setAttribute(FRAME_ANCHOR_ATTR, action.id);
    return;
  }
  link.setAttribute("href", action.url);
  link.removeAttribute("download");
  link.removeAttribute("ping");
  if (action.url.startsWith("mailto:")) {
    // 本文が `<base target="_blank">` を持つ場合も、空のタブを残さない
    link.setAttribute("target", "_self");
    return;
  }
  link.setAttribute("target", "_blank");
  link.setAttribute("rel", "noopener noreferrer");
};

/** 描く前の HTML のリンクを、受け手が無くても新規のタブで開く・枠の中で移らない属性に書き換える。リンクが無ければ `source` のまま返却する */
export const rewriteFrameLinks = (source: string): string => {
  const doc = new DOMParser().parseFromString(source, "text/html");
  const links = [...doc.querySelectorAll("a, area")].flatMap((link) => {
    const href = hrefOf(link);
    return href === null ? [] : [{ link, href }];
  });
  if (links.length === 0) return source;
  for (const link of links) rewriteLink(link);
  // 解析と書き出しの往復で先頭の改行が 1 つ失われるため、1 つ追加する
  for (const element of doc.querySelectorAll("pre, textarea")) {
    if (element.firstChild?.nodeType === Node.TEXT_NODE && element.firstChild.textContent?.startsWith("\n") === true) element.prepend("\n");
  }
  const doctype = doc.doctype === null ? "" : new XMLSerializer().serializeToString(doc.doctype);
  return `${doctype}${doc.documentElement.outerHTML}`;
};

/** `style` 属性の値を、本文の CSS の `!important` より優先される形にする */
const important = (styles: Record<string, string>): string => Object.entries(styles).map(([name, value]) => `${name}:${value} !important`).join(";");

/** 見えない `details` の大きさと位置（本文の配置を変えない） */
const HIDDEN_STYLE = important({ display: "block", position: "absolute", width: "1px", height: "1px", "min-width": "0", "min-height": "0", margin: "0", padding: "0", border: "0", overflow: "hidden", "clip-path": "inset(50%)" });

/** `href` を除去したリンクの見た目。本文の CSS の指定を優先し、Enter を受ける `summary` にフォーカスがある間は元のリンクに輪郭を付ける */
const ANCHOR_CSS =
  `:where(a[${FRAME_ANCHOR_ATTR}]:not(svg *)){color:-webkit-link;text-decoration:underline;cursor:pointer}` +
  `a[${FRAME_ANCHOR_ATTR}]:has(summary:focus-visible){outline:auto -webkit-focus-ring-color}`;

/** 操作すると開閉が変わる `details` と `summary` を作る */
const createToggle = ({ doc, label }: { doc: Document; label: string }): { details: HTMLDetailsElement; summary: HTMLElement } => {
  const details = doc.createElement("details");
  const summary = doc.createElement("summary");
  summary.setAttribute("role", "link");
  summary.setAttribute("aria-label", label);
  details.append(summary);
  return { details, summary };
};

/** `area` の矩形（画像の位置に `coords` の範囲を追加する） */
const areaRect = (area: Element): DOMRect => {
  const name = area.closest("map")?.getAttribute("name") ?? "";
  const image = [...area.ownerDocument.querySelectorAll("img[usemap]")].find((candidate) => candidate.getAttribute("usemap") === `#${name}`);
  const base = image?.getBoundingClientRect() ?? new DOMRect();
  const coords = (area.getAttribute("coords") ?? "").split(/[\s,]+/).map(Number);
  const [x = 0, y = 0, radius = 0] = coords;
  const shape = area.getAttribute("shape") ?? "rect";
  if (shape === "default" || coords.length < 3) return base;
  if (shape === "circle") return new DOMRect(base.left + x - radius, base.top + y - radius, radius * 2, radius * 2);
  const xs = coords.filter((_, index) => index % 2 === 0);
  const ys = coords.filter((_, index) => index % 2 === 1);
  const left = Math.min(...xs);
  const top = Math.min(...ys);
  return new DOMRect(base.left + left, base.top + top, Math.max(...xs) - left, Math.max(...ys) - top);
};

/** 移動先の `id` と、操作されたかを参照して元に戻す処理 */
type Trigger = { id: string; take: () => boolean };

/** 開閉が変わったかを、前に参照した開閉と比べる */
const toggleTrigger = ({ id, details }: { id: string; details: HTMLDetailsElement }): Trigger => {
  let open = details.open;
  return {
    id,
    take: () => {
      if (details.open === open) return false;
      open = details.open;
      return true;
    },
  };
};

/** 行の中の `a` に、押下を受けるチェックボックスの `label` と、Enter を受ける見えない `summary` を追加する */
const attachInline = ({ doc, link, id }: { doc: Document; link: Element; id: string }): Trigger[] => {
  const { details } = createToggle({ doc, label: link.textContent });
  details.setAttribute("style", HIDDEN_STYLE);
  const label = doc.createElement("label");
  label.setAttribute("style", important({ display: "contents", cursor: "inherit" }));
  const input = doc.createElement("input");
  input.type = "checkbox";
  input.setAttribute("style", important({ display: "none" }));
  label.append(...link.childNodes, input);
  link.append(label, details);
  const press: Trigger = {
    id,
    take: () => {
      if (!input.checked) return false;
      input.checked = false;
      return true;
    },
  };
  return [press, toggleTrigger({ id, details })];
};

/** SVG の `a` と `area` に重ねる、透明な `summary` を文書の末尾に追加する。`place` はリンクの位置に合わせる（変わった場合のみ書き込む） */
const attachOverlay = ({ doc, link, id }: { doc: Document; link: Element; id: string }): { trigger: Trigger; place: () => void } => {
  const isArea = link.localName === "area";
  const { details, summary } = createToggle({ doc, label: (isArea ? link.getAttribute("alt") : link.textContent) ?? "" });
  details.setAttribute("style", important({ display: "contents" }));
  doc.documentElement.append(details);
  let placed = "";
  const place = (): void => {
    const rect = isArea ? areaRect(link) : link.getBoundingClientRect();
    const left = rect.left + (doc.defaultView?.scrollX ?? 0);
    const top = rect.top + (doc.defaultView?.scrollY ?? 0);
    const next = `${String(left)},${String(top)},${String(rect.width)},${String(rect.height)}`;
    if (next === placed) return;
    placed = next;
    summary.setAttribute("style", important({ display: "block", position: "absolute", left: `${String(left)}px`, top: `${String(top)}px`, width: `${String(rect.width)}px`, height: `${String(rect.height)}px`, margin: "0", padding: "0", border: "0", "list-style": "none", cursor: "pointer" }));
  };
  return { trigger: toggleTrigger({ id, details }), place };
};

/** 選択の両端（空の選択は null） */
type Ends = readonly [Node, number, Node, number] | null;

const selectionEnds = (doc: Document): Ends => {
  const selection = doc.getSelection();
  if (selection === null || selection.rangeCount === 0 || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  return [range.startContainer, range.startOffset, range.endContainer, range.endOffset];
};

const sameEnds = ({ left, right }: { left: Ends; right: Ends }): boolean => left === right || (left !== null && right !== null && left.every((value, index) => value === right[index]));

type WatchFrameOptions = {
  frame: HTMLIFrameElement;
  /** 枠の文書（解析を終えたもの） */
  doc: Document;
  /** `#` のリンクが操作された。移動先の `id` を引き渡す */
  onAnchor: (id: string) => void;
  /** 選択が変わり、ポインターを離した */
  onSelectionEnd: () => void;
};

/** 枠の文書を描画ごとに参照し、`#` のリンクの操作と選択の変化を通知する。枠を削除するか、枠の文書が置き換わったら終える */
export const watchFrame = ({ frame, doc, onAnchor, onSelectionEnd }: WatchFrameOptions): void => {
  const triggers: Trigger[] = [];
  const places: (() => void)[] = [];
  const links = [...doc.querySelectorAll(`a[${FRAME_ANCHOR_ATTR}], area[${FRAME_ANCHOR_ATTR}]`)];
  if (links.length > 0) {
    const style = doc.createElement("style");
    // 本文の CSS が全ての要素の表示を指定しても、中身を表示しない
    style.setAttribute("style", important({ display: "none" }));
    style.textContent = ANCHOR_CSS;
    doc.head.prepend(style);
  }
  for (const link of links) {
    const id = link.getAttribute(FRAME_ANCHOR_ATTR) ?? "";
    if (link.localName === "area" || link.namespaceURI === SVG_NS) {
      const { trigger, place } = attachOverlay({ doc, link, id });
      triggers.push(trigger);
      places.push(place);
    } else {
      triggers.push(...attachInline({ doc, link, id }));
    }
  }
  let reported: Ends = null;
  const tick = (): void => {
    if (!frame.isConnected || frame.contentDocument !== doc) return;
    for (const place of places) place();
    const current = selectionEnds(doc);
    const operated = triggers.filter(({ take }) => take()).at(-1);
    // リンクの文をなぞって選んだ直後は移動しない
    if (operated !== undefined && (current === null || sameEnds({ left: current, right: reported }))) onAnchor(operated.id);
    if (!doc.documentElement.matches(":active") && !sameEnds({ left: current, right: reported })) {
      reported = current;
      onSelectionEnd();
    }
    requestAnimationFrame(tick);
  };
  tick();
};
