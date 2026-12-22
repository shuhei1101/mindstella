// PoC: allow-scripts の無い枠のリンクと選択を、受け手に依存せずに扱う
import { htmlLinkAction, htmlSelectionLocation } from "@/shared/core/body-links";
import { highlightFrameQuote, htmlFrameElement } from "@/shared/core/html-frame";

type Anchor = "keep" | "srcdoc" | "active" | "nested" | "summary" | "overlay" | "label";
type Setup = { mode: "current" | "rewrite" | "csp"; anchor: Anchor; source: string; marks?: { added: number[]; changed: number[] }; selectable?: boolean };
const XLINK = "http://www.w3.org/1999/xlink";
const log = { selects: [] as { text: string; at: number; width: number }[], clears: 0, polls: 0, pollMs: 0, dead: null as boolean | null };

/** 親の画面から登録した受け手が呼ばれるかを、枠の文書へ送信したイベントで同期で判定する */
const listenersDead = (doc: Document): boolean => {
  let called = false;
  const probe = (): void => { called = true; };
  doc.addEventListener("poc-probe", probe);
  doc.dispatchEvent(new Event("poc-probe"));
  doc.removeEventListener("poc-probe", probe);
  return !called;
};

/** 端末のブラウザーで受け手が止まるかを、空の枠で 1 回だけ判定する */
const probeEnvironment = async (): Promise<boolean> => {
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-same-origin");
  frame.srcdoc = "<p>x</p>";
  document.body.append(frame);
  await new Promise((resolve) => frame.addEventListener("load", resolve, { once: true }));
  const dead = listenersDead(frame.contentDocument!);
  frame.remove();
  return dead;
};

/** 描く前に、リンクの属性を書き換える */
const rewrite = (source: string, anchor: Anchor, fallback: boolean): string => {
  const parsed = new DOMParser().parseFromString(source, "text/html");
  for (const link of parsed.querySelectorAll("a, area")) {
    const href = link.getAttribute("href") ?? link.getAttributeNS(XLINK, "href");
    if (href === null) continue;
    const action = htmlLinkAction(href);
    if (action.kind === "open") {
      link.setAttribute("href", action.url);
      link.setAttribute("target", "_blank");
      link.setAttribute("rel", "noopener noreferrer");
    } else if (action.kind === "none") {
      link.removeAttribute("href");
      link.removeAttributeNS(XLINK, "href");
    } else if (fallback) {
      link.removeAttribute("target");
      link.setAttribute("data-poc-anchor", action.id);
      if (anchor === "srcdoc") link.setAttribute("href", `about:srcdoc${href.trim()}`);
      if (anchor === "nested") {
        link.setAttribute("href", `about:blank#${encodeURIComponent(action.id)}`);
        link.setAttribute("target", "poc-anchor");
      }
      if (anchor === "active" || anchor === "summary" || anchor === "overlay" || anchor === "label") {
        link.removeAttribute("href");
        link.removeAttributeNS(XLINK, "href");
      }
      if (anchor === "active") {
        link.setAttribute("tabindex", "0");
        link.setAttribute("role", "link");
      }
    }
  }
  return `<!doctype html>${parsed.documentElement.outerHTML}`;
};

const scrollTo = (frame: HTMLIFrameElement, id: string): void => {
  const target = frame.contentDocument?.getElementById(id);
  const scroller = document.querySelector<HTMLElement>(".panel-body")!;
  if (target === null || target === undefined) return;
  scroller.scrollTop += frame.getBoundingClientRect().top + frame.clientTop + target.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
};

/** 受け手が止まる枠で、押下と選択を描画ごとの参照で求める */
const watch = (frame: HTMLIFrameElement, anchor: Anchor, selectable: boolean): void => {
  const doc = frame.contentDocument!;
  const href = doc.location.href;
  let nested: HTMLIFrameElement | null = null;
  const placeNested = (): void => {
    nested?.remove();
    nested = doc.createElement("iframe");
    nested.name = "poc-anchor";
    nested.setAttribute("style", "display:none !important");
    nested.setAttribute("aria-hidden", "true");
    doc.documentElement.append(nested);
  };
  if (anchor === "nested") placeNested();
  const opened = new Map<HTMLDetailsElement, boolean>();
  if (anchor === "summary" || anchor === "overlay") {
    for (const link of doc.querySelectorAll("a[data-poc-anchor]")) {
      if (link instanceof doc.defaultView!.SVGElement) continue;
      const details = doc.createElement("details");
      const summary = doc.createElement("summary");
      details.setAttribute("style", "display:contents");
      summary.setAttribute("style", "display:inline;list-style:none;cursor:pointer");
      summary.setAttribute("role", "link");
      link.replaceWith(details);
      summary.append(link);
      details.append(summary);
      opened.set(details, false);
    }
  }
  // 押下は label と隠したチェックボックス、キーボードの Enter は行の外に配置した summary で受ける（行の配置と文字の選択を変えない）
  const boxes: { input: HTMLInputElement; id: string }[] = [];
  if (anchor === "label") {
    for (const link of doc.querySelectorAll("a[data-poc-anchor]")) {
      if (link instanceof doc.defaultView!.SVGElement) continue;
      const label = doc.createElement("label");
      const input = doc.createElement("input");
      const details = doc.createElement("details");
      const summary = doc.createElement("summary");
      input.type = "checkbox";
      input.setAttribute("style", "display:none");
      label.setAttribute("style", "cursor:pointer");
      label.append(...link.childNodes, input);
      details.setAttribute("style", "position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)");
      details.setAttribute("data-poc-anchor", link.getAttribute("data-poc-anchor")!);
      details.setAttribute("data-poc-for", link.id);
      summary.setAttribute("role", "link");
      summary.setAttribute("aria-label", link.textContent ?? "");
      details.append(summary);
      link.append(label, details);
      opened.set(details, false);
      boxes.push({ input, id: link.getAttribute("data-poc-anchor")! });
    }
  }
  // SVG の a と area は summary で包めないため、同じ位置に透明な summary を重ねる
  const overlays: { link: Element; summary: HTMLElement; box: string }[] = [];
  if (anchor === "overlay" || anchor === "label") {
    for (const link of doc.querySelectorAll("svg a[data-poc-anchor], area[data-poc-anchor]")) {
      const details = doc.createElement("details");
      const summary = doc.createElement("summary");
      details.setAttribute("style", "display:contents");
      details.setAttribute("data-poc-anchor", link.getAttribute("data-poc-anchor")!);
      summary.setAttribute("role", "link");
      details.setAttribute("data-poc-for", link.id);
      summary.setAttribute("aria-label", link.getAttribute("alt") ?? link.textContent ?? "");
      details.append(summary);
      doc.body.append(details);
      opened.set(details, false);
      overlays.push({ link, summary, box: "" });
    }
  }
  const boxOf = (link: Element): DOMRect => {
    if (link.localName !== "area") return link.getBoundingClientRect();
    const name = link.closest("map")?.getAttribute("name") ?? "";
    const image = [...doc.querySelectorAll("img[usemap]")].find((one) => one.getAttribute("usemap") === `#${name}`);
    const base = image?.getBoundingClientRect() ?? new DOMRect();
    const c = (link.getAttribute("coords") ?? "").split(/[\s,]+/).map(Number);
    const shape = link.getAttribute("shape") ?? "rect";
    if (shape === "default" || c.length < 3) return base;
    if (shape === "circle") return new DOMRect(base.left + c[0]! - c[2]!, base.top + c[1]! - c[2]!, c[2]! * 2, c[2]! * 2);
    const xs = c.filter((_, i) => i % 2 === 0); const ys = c.filter((_, i) => i % 2 === 1);
    return new DOMRect(base.left + Math.min(...xs), base.top + Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
  };
  const placeOverlays = (): void => {
    for (const one of overlays) {
      const box = boxOf(one.link);
      const style = `position:absolute;left:${box.left + doc.defaultView!.scrollX}px;top:${box.top + doc.defaultView!.scrollY}px;width:${box.width}px;height:${box.height}px;list-style:none;cursor:pointer`;
      if (style === one.box) continue;
      one.box = style;
      one.summary.setAttribute("style", style);
    }
  };
  let pressedLink: Element | null = null;
  // 選択は、端のノードと位置で比べる
  type Ends = readonly [Node, number, Node, number] | null;
  let shown: Ends = null;
  const ends = (): Ends => {
    const selection = doc.getSelection();
    if (selection === null || selection.rangeCount === 0 || selection.isCollapsed) return null;
    const range = selection.getRangeAt(0);
    return [range.startContainer, range.startOffset, range.endContainer, range.endOffset];
  };
  const same = (left: Ends, right: Ends): boolean => left === right || (left !== null && right !== null && left.every((value, index) => value === right[index]));
  const tick = (): void => {
    if (!frame.isConnected || frame.contentDocument !== doc) return;
    const begin = performance.now();
    const pressed = doc.documentElement.matches(":active");
    const key = ends();
    placeOverlays();
    if (anchor === "active") {
      const link = doc.querySelector("[data-poc-anchor]:active");
      if (link === null && pressedLink !== null && key === null) scrollTo(frame, pressedLink.getAttribute("data-poc-anchor")!);
      pressedLink = link;
    }
    if (anchor === "nested" && nested !== null) {
      const hash = nested.contentWindow?.location.hash ?? "";
      if (hash !== "") {
        placeNested();
        if (key === null || same(key, shown)) scrollTo(frame, decodeURIComponent(hash.slice(1)));
      }
    }
    for (const { input, id } of boxes) {
      if (!input.checked) continue;
      input.checked = false;
      if (key === null || same(key, shown)) scrollTo(frame, id);
    }
    if (opened.size > 0) {
      for (const [details, was] of opened) {
        if (details.open === was) continue;
        opened.set(details, details.open);
        if (key === null || same(key, shown)) scrollTo(frame, (details.getAttribute("data-poc-anchor") ?? details.querySelector("[data-poc-anchor]")!.getAttribute("data-poc-anchor"))!);
      }
    }
    if ((anchor === "keep" || anchor === "srcdoc") && doc.location.href !== href) {
      const id = decodeURIComponent(doc.location.hash.slice(1));
      try { frame.contentWindow!.history.replaceState(null, "", href); } catch { /* 書き戻せない */ }
      scrollTo(frame, id);
    }
    if (selectable && !pressed && !same(key, shown)) {
      shown = key;
      if (key === null) log.clears += 1;
      else {
        const range = doc.getSelection()!.getRangeAt(0);
        const loc = htmlSelectionLocation(range);
        log.selects.push({ text: loc?.quote ?? "", at: performance.now(), width: range.getClientRects()[0]?.width ?? 0 });
      }
    }
    log.polls += 1;
    log.pollMs += performance.now() - begin;
    requestAnimationFrame(tick);
  };
  tick();
};

const setup = async ({ mode, anchor, source, marks, selectable = true }: Setup): Promise<void> => {
  const dead = await probeEnvironment();
  log.dead = dead;
  const fallback = dead || Boolean((globalThis as { POC_NO_LISTENERS?: boolean }).POC_NO_LISTENERS);
  const frame = htmlFrameElement({
    source: mode === "rewrite" ? rewrite(source, anchor, fallback) : mode === "csp" ? source.replace("<head>", `<head><meta http-equiv="Content-Security-Policy" content="script-src 'none'">`) : source,
    selectable,
    ...(marks === undefined ? {} : { marks }),
    on: { select: ({ loc, rects }) => log.selects.push({ text: loc.quote ?? "", at: performance.now(), width: rects.first.width }), clear: () => { log.clears += 1; } },
  });
  if (mode === "rewrite") frame.setAttribute("sandbox", "allow-same-origin allow-popups allow-popups-to-escape-sandbox");
  if (mode === "csp") frame.setAttribute("sandbox", "allow-same-origin allow-scripts");
  frame.id = "frame";
  document.querySelector("#host")!.append(frame);
  for (let i = 0; i < 300 && !frame.hasAttribute("data-rendered"); i += 1) await new Promise((resolve) => setTimeout(resolve, 10));
  if (mode === "rewrite" && fallback) watch(frame, anchor, selectable);
  Object.assign(globalThis, { pocDoc: frame.contentDocument });
};
Object.assign(globalThis, { poc: { setup, log, highlightFrameQuote } });
