import { afterEach, describe, expect, test, vi } from "vitest";

import { FRAME_READY_EVENT, highlightFrameQuote, htmlFrameElement } from "@/shared/core/html-frame";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

/** 1 ピクセルの画像 */
const IMAGE = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";

/** 段落と画像を持つ、枠の初めの高さより高い本文 */
const SOURCE = `<!doctype html><html><body style="margin:0"><p data-line="1" data-line-end="1">段落の文</p><img src="${IMAGE}" alt=""><div style="height:400px"></div></body></html>`;

/** `FRAME_READY_EVENT` の時点で、枠が `data-rendered` を持ち、高さが中身に合っているか */
const isReady = (frame: HTMLIFrameElement): boolean =>
  frame.hasAttribute("data-rendered") && frame.clientHeight > 0 && frame.clientHeight === frame.contentDocument?.documentElement.scrollHeight;

/** 枠が送信した `FRAME_READY_EVENT` と `load` の順 */
const recordEvents = (frame: HTMLIFrameElement): string[] => {
  const events: string[] = [];
  frame.addEventListener(FRAME_READY_EVENT, () => events.push(isReady(frame) ? "ready:fitted" : `ready:${String(frame.clientHeight)}px`));
  frame.addEventListener("load", () => events.push("load"));
  return events;
};

/** 枠の `load` の後、残る処理が済むまで待つ */
const settled = async (frame: HTMLIFrameElement): Promise<void> => {
  await new Promise((resolve) => { frame.addEventListener("load", resolve, { once: true }); });
  await new Promise((resolve) => setTimeout(resolve, 100));
};

/** 枠が残る処理を終えるまで待つ */
const rendered = async (frame: HTMLIFrameElement): Promise<void> => {
  await vi.waitFor(() => { expect(frame.hasAttribute("data-rendered")).toBe(true); }, WAIT_TIMEOUT_MS);
};

/** スクロールを実行する次の描画を待つ */
const scrolled = async (): Promise<void> => {
  for (let count = 0; count < 2; count += 1) await new Promise((resolve) => requestAnimationFrame(resolve));
};

/** 高さ 240px の縦にスクロールする領域に、枠とその後ろの段落を配置する */
const mountInScroller = (frame: HTMLIFrameElement): HTMLElement => {
  const scroller = document.createElement("div");
  scroller.style.cssText = "height:240px;overflow-y:auto";
  const after = document.createElement("p");
  after.style.height = "300px";
  scroller.append(frame, after);
  document.body.append(scroller);
  return scroller;
};

/** 枠の中の要素の、スクロール領域の上端からの距離 */
const offsetIn = ({ scroller, frame, selector }: { scroller: HTMLElement; frame: HTMLIFrameElement; selector: string }): number =>
  frame.getBoundingClientRect().top + frame.clientTop + (frame.contentDocument?.querySelector(selector)?.getBoundingClientRect().top ?? Number.NaN) - scroller.getBoundingClientRect().top;

/** 枠の文書の要素の文を選ぶ */
const selectText = ({ frame, selector }: { frame: HTMLIFrameElement; selector: string }): void => {
  const text = frame.contentDocument?.querySelector(selector)?.firstChild ?? null;
  if (text === null) throw new Error("選ぶ文が無い");
  frame.contentDocument?.getSelection()?.setBaseAndExtent(text, 0, text, text.textContent?.length ?? 0);
};

afterEach(() => { document.body.replaceChildren(); });

describe("htmlFrameElement", () => {
  // 枠の読み込みを終える前に、文書を 1 回のみ処理する（正常系）
  test("html_frame_element", async () => {
    // 準備
    const frame = htmlFrameElement({ source: SOURCE });
    const events = recordEvents(frame);
    const loaded = settled(frame);
    // 実行
    document.body.append(frame);
    await loaded;
    // 検証
    expect(events).toEqual(["ready:fitted", "load"]);
    expect(frame.clientHeight).toBeGreaterThan(400);
  });

  // 大きさを持たない枠は読み込みを終えた時に処理する（正常系）
  test("html_frame_element_when_hidden", async () => {
    // 準備
    const hidden = document.createElement("div");
    hidden.style.display = "none";
    document.body.append(hidden);
    const frame = htmlFrameElement({ source: SOURCE });
    const events = recordEvents(frame);
    const loaded = settled(frame);
    // 実行
    hidden.append(frame);
    await loaded;
    // 検証
    expect(frame.hasAttribute("data-rendered")).toBe(true);
    expect(events.filter((name) => name.startsWith("ready"))).toHaveLength(1);
  });

  // どのブラウザーでも、# のリンクで本文のスクロール領域を移動先までスクロールする（正常系）
  test("html_frame_element_when_anchor", async () => {
    // 準備
    const frame = htmlFrameElement({ source: '<!doctype html><html><body style="margin:0"><p><a href="#usage">使い方へ</a></p><div style="height:900px"></div><h2 id="usage">使い方</h2><div style="height:600px"></div></body></html>' });
    const scroller = mountInScroller(frame);
    await rendered(frame);
    // 実行（受け手が動かないブラウザーでは、リンクの文を包む label が押下を受ける）
    const link = frame.contentDocument?.querySelector("a");
    (link?.querySelector<HTMLElement>("label") ?? link)?.click();
    // 検証
    await vi.waitFor(() => { expect(Math.abs(offsetIn({ scroller, frame, selector: "#usage" }))).toBeLessThanOrEqual(1); }, WAIT_TIMEOUT_MS);
    expect(frame.contentDocument?.URL).toBe("about:srcdoc");
  });

  // どのブラウザーでも、選んだ範囲を通知し、選択を空にすると解除を通知する（正常系）
  test.each([
    { name: "selectable", selectable: true, calls: 1 },
    { name: "not_selectable", selectable: false, calls: 0 },
  ])("html_frame_element_when_selected ($name)", async ({ selectable, calls }) => {
    // 準備
    const select = vi.fn();
    const clear = vi.fn();
    const frame = htmlFrameElement({ source: SOURCE, selectable, on: { select, clear } });
    document.body.append(frame);
    await rendered(frame);
    // 実行・検証（段落の文を選ぶ）
    selectText({ frame, selector: "p" });
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(select).toHaveBeenCalledTimes(calls);
    if (calls > 0) expect(select.mock.calls[0]?.[0]).toMatchObject({ loc: { quote: "段落の文" } });
    // 実行・検証（選択を空にする）
    frame.contentDocument?.getSelection()?.removeAllRanges();
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(clear).toHaveBeenCalledTimes(calls);
  });

  // 高さを合わせ直しても、本文のスクロール領域の位置を変えない（正常系）
  test("html_frame_element_when_resized", async () => {
    // 準備
    const frame = htmlFrameElement({ source: '<!doctype html><html><body style="margin:0"><div id="box" style="height:400px"></div></body></html>' });
    frame.style.border = "0";
    const scroller = mountInScroller(frame);
    await rendered(frame);
    scroller.scrollTop = scroller.scrollHeight;
    const before = scroller.scrollTop;
    // 実行
    const box = frame.contentDocument?.querySelector<HTMLElement>("#box");
    if (box !== null && box !== undefined) box.style.height = "600px";
    await vi.waitFor(() => { expect(frame.clientHeight).toBe(600); }, WAIT_TIMEOUT_MS);
    // 検証
    expect(before).toBeGreaterThan(0);
    expect(scroller.scrollTop).toBe(before);
  });
});

describe("highlightFrameQuote", () => {
  // 処理の前に呼ばれた場合は、処理を終えてから示す（正常系）
  test("highlight_frame_quote_when_not_rendered", async () => {
    // 準備
    const frame = htmlFrameElement({ source: SOURCE });
    let highlighted: boolean | null = null;
    document.body.append(frame);
    // 実行
    highlightFrameQuote({ frame, loc: { kind: "body", quote: "段落の文", prefix: "", suffix: "" } });
    frame.addEventListener(FRAME_READY_EVENT, () => {
      highlighted = frame.contentDocument?.querySelector("p")?.hasAttribute("data-loc-hit") ?? false;
    });
    await settled(frame);
    // 検証
    expect(highlighted).toBe(true);
  });

  /** 1,000px 離れた 2 つの段落を持つ本文 */
  const FAR = '<!doctype html><html><body style="margin:0"><p id="p1" data-line="1" data-line-end="1">1 つ目の文</p><div style="height:1000px"></div><p id="p2" data-line="3" data-line-end="3">2 つ目の文</p><div style="height:600px"></div></body></html>';
  const quoteOf = (quote: string) => ({ kind: "body", quote, prefix: "", suffix: "" }) as const;
  /** マーカーを持つ要素の ID の並び */
  const hits = (frame: HTMLIFrameElement): string[] => [...(frame.contentDocument?.querySelectorAll("[data-loc-hit]") ?? [])].map((element) => element.id);

  // 表示範囲の外にある箇所を、表示範囲に入れる（正常系）
  test.each([{ name: "before", wait: false }, { name: "after", wait: true }])("highlight_frame_quote_when_out_of_view ($name)", async ({ wait }) => {
    // 準備
    const frame = htmlFrameElement({ source: FAR });
    const scroller = mountInScroller(frame);
    if (wait) await rendered(frame);
    // 実行
    highlightFrameQuote({ frame, loc: quoteOf("2 つ目の文") });
    await rendered(frame);
    await scrolled();
    // 検証
    const top = offsetIn({ scroller, frame, selector: "#p2" });
    expect(top).toBeGreaterThanOrEqual(0);
    expect(top).toBeLessThan(scroller.clientHeight);
  });

  // 呼んだ直後にルーターが領域の位置を前へ戻しても、箇所を表示範囲に入れる（正常系）
  test("highlight_frame_quote_when_scroll_restored", async () => {
    // 準備
    const frame = htmlFrameElement({ source: FAR });
    const scroller = mountInScroller(frame);
    await rendered(frame);
    // 実行
    highlightFrameQuote({ frame, loc: quoteOf("2 つ目の文") });
    scroller.scrollTop = 0;
    await scrolled();
    // 検証
    const top = offsetIn({ scroller, frame, selector: "#p2" });
    expect(top).toBeGreaterThanOrEqual(0);
    expect(top).toBeLessThan(scroller.clientHeight);
  });

  // 戻り値の関数で、示した箇所を元に戻す（正常系）
  test("highlight_frame_quote_when_cleared (switched)", async () => {
    // 準備
    const frame = htmlFrameElement({ source: FAR });
    mountInScroller(frame);
    await rendered(frame);
    const styles = frame.contentDocument?.querySelectorAll("style").length;
    // 実行
    highlightFrameQuote({ frame, loc: quoteOf("1 つ目の文") })();
    const cleared = frame.contentDocument?.querySelectorAll("style").length;
    highlightFrameQuote({ frame, loc: quoteOf("2 つ目の文") });
    // 検証
    expect(cleared).toBe(styles);
    expect(hits(frame)).toEqual(["p2"]);
  });

  // 処理の前に取り消した箇所は、処理の後も示さない（正常系）
  test("highlight_frame_quote_when_cleared (before_rendered)", async () => {
    // 準備
    const frame = htmlFrameElement({ source: FAR });
    mountInScroller(frame);
    // 実行
    highlightFrameQuote({ frame, loc: quoteOf("1 つ目の文") })();
    await rendered(frame);
    // 検証
    expect(hits(frame)).toEqual([]);
  });
});
