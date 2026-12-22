import { afterEach, describe, expect, test } from "vitest";

import { FRAME_READY_EVENT, highlightFrameQuote, htmlFrameElement } from "@/shared/core/html-frame";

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
  await new Promise((resolve) => frame.addEventListener("load", resolve, { once: true }));
  await new Promise((resolve) => setTimeout(resolve, 100));
};

afterEach(() => document.body.replaceChildren());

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
});

describe("highlightFrameQuote", () => {
  // 処理の前に呼ばれた場合は、処理を終えてから示す（正常系）
  test("highlight_frame_quote_when_not_rendered", async () => {
    // 準備
    const frame = htmlFrameElement({ source: SOURCE });
    let highlighted: boolean | null = null;
    document.body.append(frame);
    // 実行
    highlightFrameQuote({ frame, loc: { kind: "body", quote: "段落の文", prefix: "", suffix: "" }, scroller: null });
    frame.addEventListener(FRAME_READY_EVENT, () => {
      highlighted = frame.contentDocument?.querySelector("p")?.hasAttribute("data-loc-hit") ?? false;
    });
    await settled(frame);
    // 検証
    expect(highlighted).toBe(true);
  });
});
