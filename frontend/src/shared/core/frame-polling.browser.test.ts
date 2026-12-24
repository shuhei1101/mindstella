import { afterEach, describe, expect, test, vi } from "vitest";

import { frameListenersWork, rewriteFrameLinks, watchFrame } from "@/shared/core/frame-polling";

const XLINK = "http://www.w3.org/1999/xlink";

/** 文字列を HTML の文書として解析する */
const parse = (source: string): Document => new DOMParser().parseFromString(source, "text/html");

/** 描画を `count` 回待つ */
const frames = async (count: number): Promise<void> => {
  for (let index = 0; index < count; index += 1) await new Promise((resolve) => requestAnimationFrame(resolve));
};

/** スクリプトを動かさない枠に描き、文書の読み込みを終えた枠と文書を返却する */
const mountFrame = async ({ body, head = "" }: { body: string; head?: string }): Promise<{ frame: HTMLIFrameElement; doc: Document }> => {
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-same-origin");
  frame.style.cssText = "width:600px;height:400px;border:0";
  frame.srcdoc = `<!doctype html><html><head>${head}</head><body>${body}</body></html>`;
  const loaded = new Promise((resolve) => { frame.addEventListener("load", resolve, { once: true }); });
  document.body.append(frame);
  await loaded;
  const doc = frame.contentDocument;
  if (doc === null) throw new Error("枠の文書が無い");
  return { frame, doc };
};

/** 枠の文書の要素を 1 つ取得する */
const pick = ({ doc, selector }: { doc: Document; selector: string }): HTMLElement => {
  const element = doc.querySelector<HTMLElement>(selector);
  if (element === null) throw new Error(`${selector} が無い`);
  return element;
};

/** 要素の文を全て選ぶ */
const selectAll = ({ doc, element }: { doc: Document; element: Element }): void => {
  const walker = doc.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const text = walker.nextNode();
  if (text === null) throw new Error("文字が無い");
  doc.getSelection()?.setBaseAndExtent(text, 0, text, text.textContent?.length ?? 0);
};

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("frameListenersWork", () => {
  // ブラウザーごとの結果を返却し、2 回目は枠を作らない（正常系）
  test("frame_listeners_work", () => {
    // 準備
    const created = vi.spyOn(document, "createElement");
    const expected = !(navigator.userAgent.includes("AppleWebKit") && !navigator.userAgent.includes("Chrome"));
    // 実行
    const results = [frameListenersWork(), frameListenersWork()];
    // 検証
    expect(results).toEqual([expected, expected]);
    expect(created.mock.calls.filter(([tag]) => tag === "iframe").length).toBeLessThanOrEqual(1);
    expect(document.querySelector("iframe")).toBeNull();
  });
});

describe("rewriteFrameLinks", () => {
  const OPENED = { href: "https://example.com/a", target: "_blank", rel: "noopener noreferrer", anchor: null, download: null, ping: null };

  // リンクの種類ごとに属性を書き換える（正常系）
  test.each([
    { name: "https", link: '<a id="x" href="https://example.com/a" download ping="https://example.com/p">文</a>', expected: OPENED },
    { name: "mailto", link: '<a id="x" href="mailto:a@example.com" target="_blank">文</a>', expected: { href: "mailto:a@example.com", target: "_self", anchor: null } },
    { name: "anchor", link: '<a id="x" href="#usage" target="_blank">文</a>', expected: { href: null, target: null, anchor: "usage" } },
    { name: "encoded_anchor", link: '<a id="x" href="#%E4%BD%BF">文</a>', expected: { href: null, anchor: "使" } },
    { name: "relative", link: '<a id="x" href="./a.html">文</a>', expected: { href: null, anchor: null } },
    { name: "script", link: '<a id="x" href="javascript:alert(1)">文</a>', expected: { href: null, anchor: null } },
    { name: "svg", link: '<svg><a id="x" xlink:href="#usage"><text>文</text></a></svg>', expected: { href: null, xlink: null, anchor: "usage" } },
    { name: "area", link: '<map name="m"><area id="x" href="https://example.com/a" alt="文"></map>', expected: OPENED },
  ])("rewrite_frame_links ($name)", ({ link, expected }) => {
    // 実行
    const element = pick({ doc: parse(rewriteFrameLinks(`<!doctype html><html><body>${link}</body></html>`)), selector: "#x" });
    // 検証
    const actual = {
      href: element.getAttribute("href"),
      xlink: element.getAttributeNS(XLINK, "href"),
      target: element.getAttribute("target"),
      rel: element.getAttribute("rel"),
      anchor: element.getAttribute("data-frame-anchor"),
      download: element.getAttribute("download"),
      ping: element.getAttribute("ping"),
    };
    expect(actual).toMatchObject(expected);
  });

  // リンクが無い本文は変えない（正常系）
  test("rewrite_frame_links_when_kept (no_link)", () => {
    // 準備
    const source = "<!doctype html>\n<p>リンクの無い<b>本文</b></p>\n";
    // 実行・検証
    expect(rewriteFrameLinks(source)).toBe(source);
  });

  // 文書型の宣言を変えない（正常系）
  test.each([
    { name: "html5", doctype: "<!doctype html>" },
    { name: "xhtml", doctype: '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">' },
    { name: "none", doctype: "" },
  ])("rewrite_frame_links_when_kept ($name)", ({ doctype }) => {
    // 準備
    const source = `${doctype}<html><body><a href="#usage">文</a></body></html>`;
    const values = (doc: Document) => (doc.doctype === null ? null : [doc.doctype.name, doc.doctype.publicId, doc.doctype.systemId]);
    // 実行
    const rewritten = parse(rewriteFrameLinks(source));
    // 検証
    expect(values(rewritten)).toEqual(values(parse(source)));
    expect(rewritten.compatMode).toBe(parse(source).compatMode);
  });

  // 空行で始まる整形済みの文を変えない（正常系）
  test("rewrite_frame_links_when_kept (pre)", () => {
    // 準備
    const source = '<!doctype html><a href="#usage">文</a><pre>\n\n1 行目\n</pre>';
    // 実行・検証
    expect(pick({ doc: parse(rewriteFrameLinks(source)), selector: "pre" }).textContent).toBe(pick({ doc: parse(source), selector: "pre" }).textContent);
  });
});

describe("watchFrame", () => {
  const LINK = '<p>前の文 <a id="x" data-frame-anchor="usage">使い方</a> 後の文</p>';

  // リンクの種類によらず、操作で移動先の id を通知する（正常系）。summary は Enter と同じ動作の click で開閉する
  test.each([
    { name: "text", body: LINK, selector: "#x label" },
    { name: "enter", body: LINK, selector: "#x summary" },
    { name: "svg", body: '<svg width="200" height="40"><a id="x" data-frame-anchor="usage"><text y="20">使い方</text></a></svg>', selector: "html > details > summary" },
    { name: "area", body: '<img usemap="#m" width="100" height="100" alt=""><map name="m"><area id="x" data-frame-anchor="usage" shape="rect" coords="10,10,60,60" alt="使い方"></map>', selector: "html > details > summary" },
  ])("watch_frame_when_anchor ($name)", async ({ body, selector }) => {
    // 準備
    const { frame, doc } = await mountFrame({ body });
    const onAnchor = vi.fn();
    watchFrame({ frame, doc, onAnchor, onSelectionEnd: vi.fn() });
    await frames(2);
    // 実行
    pick({ doc, selector }).click();
    await frames(3);
    // 検証
    expect(onAnchor.mock.calls).toEqual([["usage"]]);
  });

  // 重ねた要素は元のリンクの位置と読み上げの名前を持つ（正常系）
  test.each([
    { name: "svg", body: '<svg width="200" height="40"><a id="x" data-frame-anchor="usage"><rect x="10" y="5" width="50" height="20"></rect><title>使い方</title></a></svg>' },
    { name: "area", body: '<img usemap="#m" width="100" height="100" alt=""><map name="m"><area id="x" data-frame-anchor="usage" shape="rect" coords="10,5,60,25" alt="使い方"></map>' },
  ])("watch_frame_when_overlay ($name)", async ({ body }) => {
    // 準備
    const { frame, doc } = await mountFrame({ body, head: "<style>body{margin:0}img,svg{display:block}</style>" });
    // 実行
    watchFrame({ frame, doc, onAnchor: vi.fn(), onSelectionEnd: vi.fn() });
    await frames(2);
    // 検証
    const summary = pick({ doc, selector: "html > details > summary" });
    const { left, top, width, height } = summary.getBoundingClientRect();
    expect([left, top, width, height]).toEqual([10, 5, 50, 20]);
    expect(summary.getAttribute("role")).toBe("link");
    expect(summary.getAttribute("aria-label")).toBe("使い方");
  });

  // 選択が変わるたびに 1 回通知し、選んだ直後のリンクの押下では移動しない（正常系）
  test("watch_frame_when_selection", async () => {
    // 準備
    const { frame, doc } = await mountFrame({ body: `<p id="p">段落の文</p>${LINK}` });
    const onAnchor = vi.fn();
    const onSelectionEnd = vi.fn();
    watchFrame({ frame, doc, onAnchor, onSelectionEnd });
    await frames(2);
    // 実行・検証（段落の文を選ぶ）
    selectAll({ doc, element: pick({ doc, selector: "#p" }) });
    await frames(3);
    expect(onSelectionEnd).toHaveBeenCalledTimes(1);
    // 実行・検証（選択を空にする）
    doc.getSelection()?.removeAllRanges();
    await frames(3);
    expect(onSelectionEnd).toHaveBeenCalledTimes(2);
    // 実行・検証（リンクの文を選ぶのと同時に押す）
    selectAll({ doc, element: pick({ doc, selector: "#x label" }) });
    const box = doc.querySelector<HTMLInputElement>("#x input");
    if (box !== null) box.checked = true;
    await frames(3);
    expect(onSelectionEnd).toHaveBeenCalledTimes(3);
    expect(box?.checked).toBe(false);
    expect(onAnchor).not.toHaveBeenCalled();
  });

  // 要素を追加しても、本文の配置と文字を変えない（正常系）
  test.each([
    { name: "plain", head: "" },
    { name: "important", head: "<style>*{display:block !important;margin:10px !important}</style>" },
  ])("watch_frame_when_layout ($name)", async ({ head }) => {
    // 準備
    const { frame, doc } = await mountFrame({ body: LINK, head });
    const measure = () => {
      const { left, top, width, height } = pick({ doc, selector: "#x" }).getBoundingClientRect();
      return { rect: [left, top, width, height], text: doc.body.textContent };
    };
    const before = measure();
    // 実行
    watchFrame({ frame, doc, onAnchor: vi.fn(), onSelectionEnd: vi.fn() });
    await frames(2);
    // 検証
    expect(measure()).toEqual(before);
  });

  // 1 回の描画の参照は、リンクの数に比例した回数に収まり、何も変わらなければ文書を書き換えない（正常系）
  test.each([
    { name: "small", inline: 90, overlay: 10 },
    { name: "large", inline: 900, overlay: 100 },
  ])("watch_frame_when_many_links ($name)", async ({ inline, overlay }) => {
    // 準備
    const anchors = '<p><a data-frame-anchor="usage">文</a></p>'.repeat(inline);
    const overlays = `<svg width="200" height="40">${'<a data-frame-anchor="usage"><rect width="5" height="5"></rect></a>'.repeat(overlay)}</svg>`;
    const { frame, doc } = await mountFrame({ body: anchors + overlays });
    watchFrame({ frame, doc, onAnchor: vi.fn(), onSelectionEnd: vi.fn() });
    await frames(2);
    const view = doc.defaultView;
    if (view === null) throw new Error("枠の window が無い");
    const rects = vi.spyOn(view.Element.prototype, "getBoundingClientRect");
    const selections = vi.spyOn(doc, "getSelection");
    const searches = vi.spyOn(doc, "querySelectorAll");
    const observer = new MutationObserver(() => undefined);
    observer.observe(doc, { subtree: true, childList: true, attributes: true, characterData: true });
    // 実行
    await frames(5);
    // 検証
    const ticks = selections.mock.calls.length;
    expect(ticks).toBeGreaterThanOrEqual(4);
    expect(ticks).toBeLessThanOrEqual(6);
    expect(rects).toHaveBeenCalledTimes(overlay * ticks);
    expect(searches).not.toHaveBeenCalled();
    expect(observer.takeRecords()).toEqual([]);
    observer.disconnect();
  });

  // 枠を削除したら参照を終える（正常系）
  test("watch_frame_when_removed", async () => {
    // 準備
    const { frame, doc } = await mountFrame({ body: LINK });
    watchFrame({ frame, doc, onAnchor: vi.fn(), onSelectionEnd: vi.fn() });
    await frames(2);
    // 実行
    frame.remove();
    await frames(2);
    const requested = vi.spyOn(window, "requestAnimationFrame");
    await new Promise((resolve) => setTimeout(resolve, 200));
    // 検証
    expect(requested).not.toHaveBeenCalled();
  });
});
