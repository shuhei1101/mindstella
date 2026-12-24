import { afterEach, describe, expect, test, vi } from "vitest";

import { blockMedia, embedWarning, findQuoteRange, htmlSelectionLocation, libraryNotice, linkBody, linkHeadings, markClosedSections, markExternalLinks, renderDiagrams, renderMarkdown, resolveFileSources, selectionLocation, versionFileSources, watchEmbedFailures } from "@/shared/core/body-links";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { setMdmarkSettings } from "@/shared/adapters/libraries";
import { renderedMdmark } from "@/testing/mdmark-render";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

// mdmark の代わりに、決定した HTML を描く（mdmark と同じ属性のフェンスのコードブロック 2 つ（1 つはバーを持つ）・属性の無い字下げのコードブロック・mermaid のコードブロック・範囲の中の pre）
const CODE_BLOCK_HTML = [
  '<div class="mdmark-code"><div class="mdmark-code-bar"><span class="mdmark-code-lang">json</span><button type="button" class="mdmark-code-copy">コピー</button></div><pre tabindex="0" aria-label="コード: json" data-source-line="0"><code class="language-json">{"type": "http"}</code></pre></div>',
  '<pre tabindex="0" aria-label="コード" data-source-line="4"><code>plugins/mindstella/</code></pre>',
  '<pre data-source-line="8"><code>字下げのコード</code></pre>',
  '<div class="mdmark-code"><div class="mdmark-code-bar"><span class="mdmark-code-lang">mermaid</span></div><pre tabindex="0" aria-label="コード: mermaid" data-source-line="10"><code class="language-mermaid">flowchart LR</code></pre></div>',
  '<div class="mdmark-html"><pre><code>範囲の中のコード</code></pre></div>',
  '<div class="mdmark-map"><pre><code class="language-mermaid">flowchart TB</code></pre></div>',
].join("");
// mdmark の `mount` が投げる例外（null なら投げずに描く）
const mount = vi.hoisted(() => ({ error: null as Error | null, options: [] as Record<string, unknown>[], connected: [] as { connected: boolean; parent: Element | null }[] }));
// mermaid の代わりに、呼ばれた記法を記録して SVG を返却する
const mermaidCalls = vi.hoisted(() => [] as string[]);
// mermaid の読み込みの状態と、読み込みの終了を待つ Promise（既定は読み込み済み）
const mermaidLoad = vi.hoisted(() => ({ state: "ready", promise: Promise.resolve<unknown>(null) }));
// mdmark の `render`（テストが本物か見張りを配置する）
const mdmarkRender = vi.hoisted(() => ({ current: undefined as ((options: { markdown: string }) => string) | undefined }));
vi.mock("@/shared/adapters/libraries", async (original) => ({
  mdmarkMediaConfig: (await original<typeof import("@/shared/adapters/libraries")>()).mdmarkMediaConfig,
  setMdmarkSettings: (await original<typeof import("@/shared/adapters/libraries")>()).setMdmarkSettings,
  libraryState: (name: string) => (name === "mermaid" ? mermaidLoad.state : "ready"),
  loadLibrary: () => mermaidLoad.promise,
  mdmarkMapConfig: () => undefined,
  syntaxUrl: () => "./highlightjs/",
  getLibrary: () => ({
    mount: (options: Record<string, unknown> & { el: HTMLElement }) => {
      mount.options.push(options);
      mount.connected.push({ connected: options.el.isConnected, parent: options.el.parentElement });
      if (mount.error !== null) throw mount.error;
      options.el.innerHTML = CODE_BLOCK_HTML;
    },
    initialize: () => undefined,
    // mermaid の `render(id, 記法)` と mdmark の `render({ markdown, ... })` を引数で分ける
    // eslint-disable-next-line local/object-params -- mermaid の API が位置引数で受ける
    render: (target: string | { markdown: string }, source: string) => {
      if (typeof target !== "string") return mdmarkRender.current?.(target);
      mermaidCalls.push(source);
      return Promise.resolve({ svg: `<svg id="${target}"></svg>` });
    },
  }),
}));

describe("libraryNotice", () => {
  // 2 つの文を別のブロックの要素に分ける（正常系）
  test("library_notice", () => {
    // 実行
    const notice = libraryNotice({ names: ["mdmark", "mermaid"], what: "本文" });
    // 検証
    expect(notice).toHaveAttribute("role", "alert");
    expect([...notice.children].map((child) => [child.tagName, child.textContent])).toEqual([
      ["DIV", "本文を表示できません。読み込めなかったライブラリ: mdmark・mermaid"],
      ["DIV", "通信を確認して、ページを再読み込みしてください。"],
    ]);
  });
});

describe("linkHeadings", () => {
  // 同じ文言に番号（正常系）
  test("link_headings", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = "<h2>決め方</h2><h2>決め方</h2>";
    // 実行
    linkHeadings({ root, onHeading: vi.fn(), onChangeSet: vi.fn() });
    // 検証
    expect(root.querySelectorAll("h2")[1]?.dataset["heading"]).toBe("決め方-1");
  });

  /** 埋め込んだ HTML の範囲の差分（変更前と変更後の見出し） */
  const rangeDiff = ({ before, after }: { before: string[]; after: string[] }): string => {
    const headings = (texts: string[]): string => texts.map((text) => `<h2>${text}</h2>`).join("");
    return `<div class="html-diff-range"><div data-range-view="before">${headings(before)}</div><div data-range-view="after">${headings(after)}</div></div>`;
  };
  /** 本文に付いた見出しの名前（文書の順） */
  const namesOf = (html: string): (string | undefined)[] => {
    const root = document.createElement("div");
    root.innerHTML = html;
    linkHeadings({ root, onHeading: vi.fn(), onChangeSet: vi.fn() });
    return [...root.querySelectorAll<HTMLElement>("h2")].map((heading) => heading.dataset["heading"]);
  };

  // 変更前と変更後の同じ見出しに同じ名前を付ける（正常系）
  test("link_headings_when_embedded_diff", () => {
    // 実行
    const names = namesOf(`<h2>概要</h2>${rangeDiff({ before: ["目的", "概要"], after: ["目的", "概要"] })}<h2>目的</h2>`);
    // 検証
    expect(names).toEqual(["概要", "目的", "概要-1", "目的", "概要-1", "目的-1"]);
  });

  // 変更前にのみある見出しは、今の本文と重ならない名前にする（正常系）
  test("link_headings_when_removed_in_embedded_diff", () => {
    // 実行
    const names = namesOf(`${rangeDiff({ before: ["目的", "目的"], after: ["目的"] })}${rangeDiff({ before: ["目的", "目的"], after: ["目的"] })}`);
    // 検証
    expect(names).toEqual(["目的", "目的-2", "目的", "目的-1", "目的-3", "目的-1"]);
  });

  // 削除したブロックの見出しは数えない（正常系）
  test("link_headings_when_removed_block", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div class="mdmark-diff-block" data-kind="del"><h2>付録</h2></div><h2>付録</h2>';
    // 実行
    linkHeadings({ root, onHeading: vi.fn(), onChangeSet: vi.fn() });
    // 検証
    const [removed, current] = root.querySelectorAll<HTMLElement>("h2");
    expect(current?.dataset["heading"]).toBe("付録");
    expect(removed?.dataset["heading"]).toBeUndefined();
    expect(removed?.querySelector("a")).toBeNull();
  });
});

describe("linkBody", () => {
  // ID をリンクにする（正常系）
  test("link_body", () => {
    // 準備
    const data = { decisions: [{ id: "D-1", title: "題", status: "未決定" }], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] } } as unknown as MindmapData;
    const root = document.createElement("div");
    root.innerHTML = "<p>D-1 を見る</p>";
    const onOpen = vi.fn();
    // 実行
    linkBody({ root, index: buildIndex(data), selfId: "D-9", onOpen, source: "D-1 を見る" });
    root.querySelector<HTMLElement>("[data-id='D-1']")?.click();
    // 検証
    expect(onOpen).toHaveBeenCalledWith("D-1");
  });

  // スレッドの ID と書き込みの ID をリンクにする（正常系）
  test("link_body_when_thread_ids", () => {
    // 準備
    const data = { decisions: [], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] } } as unknown as MindmapData;
    const root = document.createElement("div");
    const source = "TH-1 と TH-1-2 と TH-99 を見る";
    root.innerHTML = `<p>${source}</p>`;
    const onOpenThread = vi.fn();
    const threads = (id: string) => (id === "TH-1" ? { title: "見直し", posts: ["TH-1-1", "TH-1-2"] } : null);
    // 実行
    linkBody({ root, index: buildIndex(data), selfId: "D-9", onOpen: vi.fn(), source, threads, onOpenThread });
    // 検証
    expect(root.querySelector("[data-thread='TH-99']")).toBeNull();
    expect(root.textContent).toBe(source);
    root.querySelector<HTMLElement>("[data-thread='TH-1']:not([data-post])")?.click();
    root.querySelector<HTMLElement>("[data-post='TH-1-2']")?.click();
    expect(onOpenThread.mock.calls).toEqual([
      [{ threadId: "TH-1", postId: null }],
      [{ threadId: "TH-1", postId: "TH-1-2" }],
    ]);
  });

  // 差分を描いた本文にもリンクを付け、削除した行の中は付けない（正常系）
  test("link_body_when_diff", () => {
    // 準備
    const data = {
      decisions: [
        { id: "D-1", title: "題", status: "未決定" },
        { id: "D-2", title: "消した題", status: "未決定" },
      ],
      tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] },
    } as unknown as MindmapData;
    const root = document.createElement("div");
    root.innerHTML = '<div class="mdmark-diff-block" data-kind="add"><p>D-1 を足した</p></div><div class="mdmark-diff-block" data-kind="del"><p>D-2 を消した</p></div>';
    // 実行
    linkBody({ root, index: buildIndex(data), selfId: "D-9", onOpen: vi.fn(), source: "D-1 を足した" });
    // 検証
    expect(root.querySelector("[data-id='D-1']")).not.toBeNull();
    expect(root.querySelector("[data-id='D-2']")).toBeNull();
  });
});

describe("renderMarkdown", () => {
  // mdmark が付けた属性を残し、字下げのコードブロックの pre にだけ付ける（正常系）
  test("render_markdown_when_code_block", () => {
    // 準備
    const attributes = (pre: Element) => ({ tabindex: pre.getAttribute("tabindex"), role: pre.getAttribute("role"), label: pre.getAttribute("aria-label") });
    // 実行
    const root = renderMarkdown({ source: "```json\n{}\n```" });
    // 検証
    const outside = [...root.querySelectorAll("pre")].filter((pre) => pre.closest(".mdmark-html, .mdmark-map") === null && !pre.classList.contains("dg-raw"));
    expect(outside.map(attributes)).toEqual([
      { tabindex: "0", role: null, label: "コード: json" },
      { tabindex: "0", role: null, label: "コード" },
      { tabindex: "0", role: null, label: "コード" },
    ]);
    expect([...root.querySelectorAll("pre.dg-raw")].map((pre) => pre.getAttribute("tabindex"))).toEqual([null]);
    expect([...root.querySelectorAll(".mdmark-html pre")].map((pre) => pre.getAttribute("tabindex"))).toEqual([null]);
    expect(root.querySelectorAll(".mdmark-map .diagram").length).toBe(0);
    expect(root.querySelectorAll(".mdmark-map code.language-mermaid").length).toBe(1);
    // mermaid のコードブロックは mdmark のバーの入れ物ごと図に置き換え、バーを残さない
    expect([...root.querySelectorAll(".mdmark-code-bar .mdmark-code-lang")].map((lang) => lang.textContent)).toEqual(["json"]);
  });

  // mount が例外を送出しても再送出せず、mdmark の通知と原文を返却する（異常系）
  test("render_markdown_when_mount_failed", () => {
    // 準備
    mount.error = new TypeError("Failed to construct 'URL': Invalid URL");
    // 実行
    let root: HTMLElement;
    try {
      root = renderMarkdown({ source: "# 見出し\n\n<!-- map -->" });
    } finally {
      mount.error = null;
    }
    // 検証
    expect(root.textContent).toContain("mdmark");
    expect(root.querySelector("pre.md-raw")?.textContent).toBe("# 見出し\n\n<!-- map -->");
  });

  // 比較元の Markdown を引き渡す（正常系）
  test("render_markdown_when_base", () => {
    // 準備
    mount.options.length = 0;
    // 実行
    const root = renderMarkdown({ source: "今の段落", base: "前の段落" });
    // 検証
    const options = mount.options.at(-1) as { el: HTMLElement; baseMarkdown?: string; config: { features: Record<string, boolean> } };
    expect(options.el).toBe(root);
    expect(options.baseMarkdown).toBe("前の段落");
    expect(options.config.features["print"]).toBe(true);
  });

  // 画面と重なる mdmark の機能だけをオフにする（正常系）
  test("render_markdown_features", () => {
    // 準備
    mount.options.length = 0;
    // 実行
    renderMarkdown({ source: "本文" });
    // 検証
    const { features } = (mount.options.at(-1) as { config: { features: Record<string, boolean> } }).config;
    expect(features).not.toHaveProperty("syntax");
    expect(features).not.toHaveProperty("code");
    const off = Object.entries(features).filter(([, on]) => !on).map(([name]) => name).sort();
    expect(off).toEqual(["anchors", "back-to-top", "backlinks", "comments", "diagram-resize", "glossary", "lightbox", "mermaid", "sections", "side-toc", "toc", "views"].sort());
  });

  // sideToc を指定したときだけ右側の目次をオンにする（正常系）
  test.each([
    { name: "side_toc", options: { sideToc: true }, expected: true },
    { name: "default", options: {}, expected: false },
  ])("render_markdown_when_side_toc ($name)", ({ options, expected }) => {
    // 準備
    mount.options.length = 0;
    // 実行
    renderMarkdown({ source: "# 目的\n\n本文", ...options });
    // 検証
    const { features } = (mount.options.at(-1) as { config: { features: Record<string, boolean> } }).config;
    expect(features["side-toc"]).toBe(expected);
  });

  // mount の config.syntax.url に『libraries』の syntaxUrl() を指定する（正常系）
  test("render_markdown_when_syntax_url", () => {
    // 準備
    mount.options.length = 0;
    // 実行
    renderMarkdown({ source: "```python\nprint(1)\n```" });
    // 検証
    const { config } = mount.options.at(-1) as { config: { syntax?: { url: string } } };
    expect(config.syntax).toEqual({ url: "./highlightjs/" });
  });

  // 取り込み先の本文を渡す（正常系）
  test.each([
    { name: "includes", options: { includes: { "../files/prompt.txt": "本文" } }, expected: { "../files/prompt.txt": "本文" } },
    { name: "default", options: {}, expected: undefined },
  ])("render_markdown_when_includes ($name)", ({ options, expected }) => {
    // 準備
    mount.options.length = 0;
    // 実行
    renderMarkdown({ source: "<!-- include: {\"path\": \"../files/prompt.txt\"} -->", ...options });
    // 検証
    expect((mount.options.at(-1) as { includes?: Record<string, string> }).includes).toEqual(expected);
  });

  // mount の前に描く要素を host に配置する（正常系）
  test("render_markdown_when_host", () => {
    // 準備
    mount.connected.length = 0;
    const host = document.createElement("div");
    const previous = document.createElement("p");
    host.append(previous);
    document.body.append(host);
    // 実行
    renderMarkdown({ source: "# 目的\n\n本文", host });
    // 検証
    expect(mount.connected.at(-1)).toEqual({ connected: true, parent: host });
    expect(previous.parentElement).toBe(host);
    host.remove();
  });

  // 取り出し元を引き渡す（正常系）
  test("render_markdown_when_diff_source", async () => {
    // 準備
    mount.options.length = 0;
    // 実行
    renderMarkdown({ source: "今の段落", diffSource: { docId: "D-1", before: "前の段落", after: "今の段落" } });
    // 検証
    type Revision = { id: string };
    const options = mount.options.at(-1) as {
      docId?: string;
      diffMode?: string;
      diffControls?: boolean;
      diffSource: { revisions: (docId: string) => Promise<Revision[]>; content: (input: { docId: string; revisionId: string }) => Promise<string> };
    };
    expect(options.docId).toBe("D-1");
    expect(options.diffMode).toBe("open");
    expect(options.diffControls).toBe(false);
    const revisions = await options.diffSource.revisions("D-1");
    expect(revisions).toHaveLength(2);
    const contents = await Promise.all(revisions.map(({ id }) => options.diffSource.content({ docId: "D-1", revisionId: id })));
    expect([...contents].sort()).toEqual(["今の段落", "前の段落"].sort());
  });
});

describe("renderMarkdown の状態のキーと高さの上限", () => {
  afterEach(() => { setMdmarkSettings({ settings: undefined, ref: undefined }); });

  // 本文の状態のキーを mdmark に指定する（正常系）
  test.each([
    { name: "specified", options: { stateKey: "A-1" }, expected: { documentKey: "A-1" } },
    { name: "omitted", options: {}, expected: {} },
  ])("render_markdown_when_state_key ($name)", ({ options, expected }) => {
    // 準備
    mount.options.length = 0;
    // 実行
    renderMarkdown({ source: "本文", ...options });
    // 検証
    const given = mount.options[0] ?? {};
    expect("documentKey" in given ? { documentKey: given["documentKey"] } : {}).toEqual(expected);
  });

  // 高さの上限を、表の機能の有無によらず mdmark に指定する（正常系）
  test.each([
    { name: "specified_table", settings: { media: { "max-height": "60%" } }, table: true, expected: "60%" },
    { name: "specified_no_table", settings: { media: { "max-height": "60%" } }, table: false, expected: "60%" },
    { name: "default_table", settings: {}, table: true, expected: "40%" },
    { name: "default_no_table", settings: {}, table: false, expected: "40%" },
  ])("render_markdown_when_media_max_height ($name)", ({ settings, table, expected }) => {
    // 準備
    mount.options.length = 0;
    setMdmarkSettings({ settings, ref: undefined });
    // 実行
    renderMarkdown({ source: "本文", table });
    // 検証
    expect(mount.options[0]).toMatchObject({ config: { media: { "max-height": expected } } });
  });
});

describe("markClosedSections", () => {
  afterEach(() => {
    mdmarkRender.current = undefined;
  });

  // 閉じる指定の見出しのみに付ける（正常系）
  test.each([
    { name: "spaced", open: "<!-- section: " },
    { name: "no_space", open: "<!--section: " },
  ])("mark_closed_sections ($name)", ({ open }) => {
    // 準備
    mdmarkRender.current = renderedMdmark.render;
    const closed = `${open}{"open": false} -->`;
    const source = ["## 概要", "", "```", closed, "```", "", "## 記録", closed, "", "記録の段落", "", "## 開く", `${open}{"open": true} -->`, "", "開くの段落", "", '<!-- include: {"path": "../files/part.mark.md"} -->', ""].join("\n");
    const includes = { "../files/part.mark.md": ["## 付録", closed, "", "付録の段落", "", "## 参考", "", "参考の段落", ""].join("\n") };
    const root = document.createElement("div");
    renderedMdmark.mount({ el: root, markdown: source, config: { features: { sections: false } }, includes });
    // 実行
    markClosedSections({ root, source, includes });
    // 検証
    const headings = [...root.querySelectorAll<HTMLElement>("h2")].map((heading) => [heading.id, heading.getAttribute("data-section-open")]);
    expect(headings).toEqual([["概要", null], ["記録", "false"], ["開く", null], ["付録", "false"], ["参考", null]]);
  });

  // マーカーが無い本文では描画を追加しない（正常系）
  test("mark_closed_sections_when_no_marker", () => {
    // 準備
    const render = vi.fn(() => "");
    mdmarkRender.current = render;
    const root = document.createElement("div");
    root.innerHTML = '<h2 id="概要">概要</h2><p>段落</p>';
    // 実行
    markClosedSections({ root, source: "## 概要\n\n段落\n", includes: { "../files/part.txt": "取り込み先の本文" } });
    // 検証
    expect(render).not.toHaveBeenCalled();
    expect(root.querySelector("[data-section-open]")).toBeNull();
  });
});

describe("markExternalLinks", () => {
  // 別のオリジンのリンクだけを新規タブで開く（正常系）
  test("mark_external_links", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = [
      '<a href="https://example.com/a">別のオリジン</a>',
      `<a href="${location.origin}/w/x/">同じオリジン</a>`,
      '<a href="#id=D-1">D-1</a>',
      '<a href="#見出し">見出し</a>',
    ].join("");
    // 実行
    markExternalLinks(root);
    // 検証
    const marked = [...root.querySelectorAll("a")].map((a) => ({ text: a.textContent, target: a.getAttribute("target"), rel: a.getAttribute("rel") }));
    expect(marked).toEqual([
      { text: "別のオリジン", target: "_blank", rel: "noopener noreferrer" },
      { text: "同じオリジン", target: null, rel: null },
      { text: "D-1", target: null, rel: null },
      { text: "見出し", target: null, rel: null },
    ]);
  });
});

describe("resolveFileSources", () => {
  // 相対パスだけを配信のパスにする（正常系）
  test("resolve_file_sources", () => {
    // 準備
    window.history.pushState({}, "", "/w/mindstella-x-1/");
    const root = document.createElement("div");
    root.innerHTML = [
      '<p><img id="a" src="../files/a.png"></p>',
      '<figure><video id="b" src="../files/b.mp4#t=2" poster="../files/p.png"></video></figure>',
      '<figure><audio id="c" src="../files/c.mp3"></audio></figure>',
      '<p><img id="u" src="https://example.com/u.png"></p>',
      '<p><img id="d" src="data:image/png;base64,AA"></p>',
      '<p><img id="r" src="/r.png"></p>',
      '<div class="mdmark-html"><img id="h" src="../files/h.png"></div>',
    ].join("");
    const attr = ({ id, name }: { id: string; name: string }) => root.querySelector(`#${id}`)?.getAttribute(name);
    // 実行
    resolveFileSources(root);
    // 検証
    expect({
      a: [attr({ id: "a", name: "src" }), attr({ id: "a", name: "data-file-src" })],
      b: [attr({ id: "b", name: "src" }), attr({ id: "b", name: "data-file-src" })],
      poster: [attr({ id: "b", name: "poster" }), attr({ id: "b", name: "data-file-poster" })],
      c: [attr({ id: "c", name: "src" }), attr({ id: "c", name: "data-file-src" })],
      u: [attr({ id: "u", name: "src" }), attr({ id: "u", name: "data-file-src" })],
      d: [attr({ id: "d", name: "src" }), attr({ id: "d", name: "data-file-src" })],
      r: [attr({ id: "r", name: "src" }), attr({ id: "r", name: "data-file-src" })],
      h: [attr({ id: "h", name: "src" }), attr({ id: "h", name: "data-file-src" })],
    }).toEqual({
      a: [null, "/w/mindstella-x-1/files/a.png"],
      b: [null, "/w/mindstella-x-1/files/b.mp4#t=2"],
      poster: [null, "/w/mindstella-x-1/files/p.png"],
      c: [null, "/w/mindstella-x-1/files/c.mp3"],
      u: ["https://example.com/u.png", null],
      d: ["data:image/png;base64,AA", null],
      r: ["/r.png", null],
      h: ["../files/h.png", null],
    });
  });

  // 表のセルの中の再生のボタンの相対パスだけを配信のパスにする（正常系）
  test("resolve_file_sources_when_media_opener", () => {
    // 準備
    window.history.pushState({}, "", "/w/mindstella-x-1/");
    const root = document.createElement("div");
    root.innerHTML = [
      '<table><tr><td><button id="v" class="mdmark-media-open" type="button" data-media-kind="video" data-media-src="../files/a.mp4" data-media-poster="../files/a.png"></button></td></tr></table>',
      '<table><tr><td><button id="u" class="mdmark-media-open" type="button" data-media-kind="audio" data-media-src="https://example.com/u.m4a"></button></td></tr></table>',
    ].join("");
    const attr = ({ id, name }: { id: string; name: string }) => root.querySelector(`#${id}`)?.getAttribute(name);
    // 実行
    resolveFileSources(root);
    // 検証
    expect({ src: [attr({ id: "v", name: "data-media-src" }), attr({ id: "v", name: "data-file-media-src" })], poster: [attr({ id: "v", name: "data-media-poster" }), attr({ id: "v", name: "data-file-media-poster" })], u: attr({ id: "u", name: "data-media-src" }) }).toEqual({
      src: [null, "/w/mindstella-x-1/files/a.mp4"],
      poster: [null, "/w/mindstella-x-1/files/a.png"],
      u: "https://example.com/u.m4a",
    });
  });
});

describe("versionFileSources", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  // HEAD で取得した ETag をバージョンにした URL を設定する（正常系）
  test("version_file_sources", async () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = [
      '<video id="a" data-file-src="/w/mindstella-x-1/files/a.mp4"></video>',
      '<video id="b" data-file-src="/w/mindstella-x-1/files/a.mp4"></video>',
      '<button id="m" class="mdmark-media-open" type="button" data-file-media-src="/w/mindstella-x-1/files/a.mp4"></button>',
    ].join("");
    const fetchMock = vi.fn(() => Promise.resolve(new Response(null, { status: 200, headers: { ETag: '"1a-3e8"' } })));
    vi.stubGlobal("fetch", fetchMock);
    const attr = ({ id, name }: { id: string; name: string }) => root.querySelector(`#${id}`)?.getAttribute(name);
    // 実行
    await versionFileSources(root);
    // 検証
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/w/mindstella-x-1/files/a.mp4", { method: "HEAD", cache: "no-store" });
    const versioned = "/w/mindstella-x-1/files/a.mp4?v=%221a-3e8%22";
    expect([attr({ id: "a", name: "src" }), attr({ id: "b", name: "src" }), attr({ id: "m", name: "data-media-src" })]).toEqual([versioned, versioned, versioned]);
    expect([attr({ id: "a", name: "data-file-src" }), attr({ id: "b", name: "data-file-src" }), attr({ id: "m", name: "data-file-media-src" })]).toEqual([null, null, null]);
  });

  // バージョンを取得できなければパスのまま設定する（異常系）
  test.each([
    { name: "not_found", respond: () => Promise.resolve(new Response(null, { status: 404 })) },
    { name: "no_etag", respond: () => Promise.resolve(new Response(null, { status: 200 })) },
    { name: "network_error", respond: () => Promise.reject(new TypeError("failed")) },
  ])("version_file_sources_when_failed ($name)", async ({ respond }) => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<video id="a" data-file-src="/w/mindstella-x-1/files/a.mp4"></video>';
    vi.stubGlobal("fetch", vi.fn(respond));
    // 実行
    await versionFileSources(root);
    // 検証
    expect(root.querySelector("#a")?.getAttribute("src")).toBe("/w/mindstella-x-1/files/a.mp4");
  });
});

describe("embedWarning", () => {
  // 理由ごとの文とパスを出す（正常系）
  test.each([
    { reason: "missing" as const, text: "ファイルが見つかりません。本文のパス: files/a.mp4" },
    { reason: "unsupported" as const, text: "このファイルはブラウザで再生・表示できない形式です。本文のパス: files/a.mp4" },
  ])("embed_warning: $reason", ({ reason, text }) => {
    // 実行
    const element = embedWarning({ reason, path: "files/a.mp4" });
    // 検証
    expect(element.getAttribute("role")).toBe("alert");
    expect(element.textContent).toBe(text);
  });
});

describe("watchEmbedFailures", () => {
  // 読み込めない動画と画像の後ろに理由ごとの警告を 1 つずつ配置する（異常系）
  test("watch_embed_failures", async () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<p><video src="files/a.mp4"></video></p><p><img src="files/b.png" alt=""></p>';
    vi.stubGlobal("fetch", vi.fn((src: string) => Promise.resolve(new Response(null, { status: src.endsWith("a.mp4") ? 404 : 206 }))));
    watchEmbedFailures(root);
    const video = root.querySelector("video");
    const image = root.querySelector("img");
    // 実行
    video?.dispatchEvent(new Event("error"));
    video?.dispatchEvent(new Event("error"));
    image?.dispatchEvent(new Event("error"));
    image?.dispatchEvent(new Event("error"));
    await vi.waitFor(() => { expect(root.querySelectorAll(".embed-warning")).toHaveLength(2); }, WAIT_TIMEOUT_MS);
    // 検証
    expect(video?.nextElementSibling?.textContent).toBe("ファイルが見つかりません。本文のパス: files/a.mp4");
    expect(image?.nextElementSibling?.textContent).toBe("このファイルはブラウザで再生・表示できない形式です。本文のパス: files/b.png");
    vi.unstubAllGlobals();
  });

  // 再生のダイアログで読み込めないとき、再生のボタンの後ろに警告を 1 つ配置する（異常系）
  test("watch_embed_failures_when_media_opener", async () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<table><tr><td><button class="mdmark-media-open" type="button" data-media-kind="video" data-media-src="files/a.mp4"></button></td></tr></table>';
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(null, { status: 404 }))));
    watchEmbedFailures(root);
    const dialog = document.createElement("dialog");
    dialog.className = "mdmark-media-modal";
    dialog.innerHTML = '<div class="mdmark-media-modal-stage"><video src="files/a.mp4"></video></div>';
    root.append(dialog);
    const video = dialog.querySelector("video");
    const button = root.querySelector("button");
    // 実行
    video?.dispatchEvent(new Event("error"));
    video?.dispatchEvent(new Event("error"));
    await vi.waitFor(() => { expect(root.querySelectorAll(".embed-warning")).toHaveLength(1); }, WAIT_TIMEOUT_MS);
    // 検証
    expect(button?.nextElementSibling?.textContent).toBe("ファイルが見つかりません。本文のパス: files/a.mp4");
    vi.unstubAllGlobals();
  });
});

/** `root` の描いた文字のうち、最初に現れる `text` を選んだ範囲を作る（要素をまたぐ文字も選べる） */
const rangeOf = ({ root, text }: { root: Node; text: string }): Range => {
  const doc = root.ownerDocument ?? document;
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) nodes.push(node as Text);
  const whole = nodes.map((node) => node.data).join("");
  const begin = whole.indexOf(text);
  if (begin < 0) throw new Error(`本文に ${text} が無い`);
  const finish = begin + text.length;
  const range = doc.createRange();
  let offset = 0;
  for (const node of nodes) {
    const next = offset + node.data.length;
    if (begin >= offset && begin <= next) range.setStart(node, begin - offset);
    if (finish >= offset && finish <= next) {
      range.setEnd(node, finish - offset);
      break;
    }
    offset = next;
  }
  return range;
};

describe("selectionLocation", () => {
  afterEach(() => {
    document.body.replaceChildren();
  });

  // 本文の選択の前後の文字を取る（正常系）
  test("selection_location", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div class="md"><p>前の文。言い換えたい文後ろの文。</p></div>';
    document.body.append(root);
    // 実行
    const result = selectionLocation(rangeOf({ root, text: "言い換えたい文" }));
    // 検証
    expect(result).toEqual({ kind: "body", quote: "言い換えたい文", prefix: "前の文。", suffix: "後ろの文。" });
  });

  // 値の欄の選択はキーを持つ（正常系）
  test("selection_location_when_value", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div data-key="options[B].cons">数が多いと長い</div>';
    document.body.append(root);
    // 実行
    const result = selectionLocation(rangeOf({ root, text: "多いと" }));
    // 検証
    expect(result).toEqual({ kind: "value", key: "options[B].cons", quote: "多いと", prefix: "数が", suffix: "長い" });
  });

  // 前後の文字と選んだ文字にコードの中の文字を数えない（正常系）
  test("selection_location_when_code", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div class="md"><p>設定は <code>timeout</code> の値で決まる。</p><pre>a = 1</pre></div>';
    document.body.append(root);
    // 実行
    const result = selectionLocation(rangeOf({ root, text: "timeout の値" }));
    const inside = selectionLocation(rangeOf({ root, text: "a = 1" }));
    // 検証
    expect(result).toEqual({ kind: "body", quote: "の値", prefix: "設定は  ", suffix: "で決まる。" });
    expect(inside).toBeNull();
  });

  // 値の欄をまたぐ選択は箇所にしない（正常系）
  test("selection_location_when_across_values", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = '<div data-key="title">題の文</div><div data-key="lead">概要の文</div>';
    document.body.append(root);
    // 実行
    const result = selectionLocation(rangeOf({ root, text: "題の文概要の文" }));
    // 検証
    expect(result).toBeNull();
  });
});

describe("htmlSelectionLocation", () => {
  // 枠の中の選択の前後の文字を取る（正常系）
  test("html_selection_location", () => {
    // 準備
    const frame = document.implementation.createHTMLDocument("");
    frame.body.innerHTML = "<p>前の文。</p><p>言い<b>換え</b>たい文</p>";
    // 実行
    const result = htmlSelectionLocation(rangeOf({ root: frame.body, text: "言い換えたい文" }));
    // 検証
    expect(result).toEqual({ kind: "body", quote: "言い換えたい文", prefix: "前の文。", suffix: "" });
  });
});

describe("findQuoteRange", () => {
  /** 段落を並べた要素を作る */
  const paragraphs = (...texts: string[]): HTMLElement => {
    const root = document.createElement("div");
    for (const text of texts) {
      const paragraph = document.createElement("p");
      paragraph.textContent = text;
      root.append(paragraph);
    }
    return root;
  };

  // 前後の文字で同じ文のどれかを決める（正常系）
  test("find_quote_range", () => {
    // 準備
    const root = paragraphs("同じ文", "間の文", "同じ文");
    // 実行
    const range = findQuoteRange({ root, loc: { kind: "body", quote: "同じ文", prefix: "同じ文間の文", suffix: "" } });
    // 検証
    expect(range?.toString()).toBe("同じ文");
    expect(range?.startContainer.parentElement).toBe(root.children[2]);
  });

  // 前後の文字が合わなくても 1 か所なら決める（正常系）
  test("find_quote_range_when_unique", () => {
    // 準備
    const root = paragraphs("書き直した前の文。言い換えたい文");
    // 実行
    const range = findQuoteRange({ root, loc: { kind: "body", quote: "言い換えたい文", prefix: "前の文。", suffix: "後ろの文。" } });
    // 検証
    expect(range?.toString()).toBe("言い換えたい文");
  });

  // コードの中の文字を数えずに前後の文字と照らす（正常系）
  test("find_quote_range_when_code", () => {
    // 準備
    const root = document.createElement("div");
    root.innerHTML = "<p>設定は <code>timeout</code> の値で決まる。</p><p>後も値で決まる。</p>";
    // 実行
    const range = findQuoteRange({ root, loc: { kind: "body", quote: "値で決まる", prefix: "設定は  の", suffix: "" } });
    // 検証
    expect(range?.toString()).toBe("値で決まる");
    expect(range?.startContainer.parentElement).toBe(root.children[0]);
  });

  // 決まらなければ範囲を返却しない（正常系）
  test.each([
    { name: "ambiguous", quote: "同じ文", prefix: "無い文" },
    { name: "missing", quote: "本文に無い文", prefix: "" },
  ])("find_quote_range_when_ambiguous: $name", ({ quote, prefix }) => {
    // 準備
    const root = paragraphs("同じ文", "同じ文");
    // 実行
    const range = findQuoteRange({ root, loc: { kind: "body", quote, prefix, suffix: "" } });
    // 検証
    expect(range).toBeNull();
  });
});

describe("blockMedia", () => {
  // 再生させない間だけ、再生のダイアログを再生を始めずに開かせる（正常系）
  test("block_media_when_media_autoplay", () => {
    // 準備
    mount.options.length = 0;
    const host = document.createElement("div");
    host.append(renderMarkdown({ source: "本文" }));
    document.body.append(host);
    const mediaAutoplay = mount.options[0]?.["mediaAutoplay"] as () => boolean;
    // 実行
    const before = mediaAutoplay();
    const restore = blockMedia({ root: host, onBlockedPlay: vi.fn() });
    const blocked = mediaAutoplay();
    restore();
    const after = mediaAutoplay();
    host.remove();
    // 検証
    expect([before, blocked, after]).toEqual([true, false, true]);
  });
});

describe("renderDiagrams", () => {
  afterEach(() => {
    document.body.replaceChildren();
    mermaidLoad.state = "ready";
    mermaidLoad.promise = Promise.resolve(null);
  });

  /** mermaid を読み込みの途中にし、読み込みを終える関数を返却する */
  const holdMermaid = (): ((state: "ready" | "failed") => void) => {
    let resolve = (): void => undefined;
    mermaidLoad.state = "loading";
    mermaidLoad.promise = new Promise((settle) => {
      resolve = () => { settle(null); };
    });
    return (state) => {
      mermaidLoad.state = state;
      resolve();
    };
  };

  /** 段落と、指定した記法の図を持つ本文を文書に入れる */
  const appendBody = (source: string): { root: HTMLElement; holder: Element | null; paragraph: Element | null } => {
    const root = document.createElement("div");
    root.innerHTML = `<p>段落</p><figure class="diagram"><div class="mermaid" data-source="${source}"></div></figure>`;
    document.body.append(root);
    return { root, holder: root.querySelector(".mermaid"), paragraph: root.querySelector("p") };
  };

  // 読み込みを待つ間は入れ物を空にし、終えたら図だけを描く（正常系）
  test("render_diagrams_when_loading", async () => {
    // 準備
    mermaidCalls.length = 0;
    const finish = holdMermaid();
    const { root, holder, paragraph } = appendBody("flowchart RL");
    // 実行
    const drawn = renderDiagrams(root);
    await Promise.resolve();
    const waiting = { calls: [...mermaidCalls], html: holder?.innerHTML };
    finish("ready");
    await drawn;
    // 検証
    expect(waiting).toEqual({ calls: [], html: "" });
    expect(mermaidCalls).toEqual(["flowchart RL"]);
    expect(holder?.querySelector("svg")).not.toBeNull();
    expect(root.querySelector("p")).toBe(paragraph);
  });

  // 読み込めなかったら通知と原文を入れる（異常系）
  test("render_diagrams_when_load_failed", async () => {
    // 準備
    const finish = holdMermaid();
    const { root, holder } = appendBody("flowchart BT");
    // 実行
    const drawn = renderDiagrams(root);
    await Promise.resolve();
    const waiting = holder?.innerHTML;
    finish("failed");
    await drawn;
    // 検証
    expect(waiting).toBe("");
    expect(holder).toHaveTextContent("読み込めなかったライブラリ: mermaid");
    expect(holder?.querySelector("pre.dg-raw")).toHaveTextContent("flowchart BT");
  });

  // 待つ間に文書から外れた本文は描かない（正常系）
  test("render_diagrams_when_removed", async () => {
    // 準備
    mermaidCalls.length = 0;
    const finish = holdMermaid();
    const { root, holder } = appendBody("flowchart TD");
    // 実行
    const drawn = renderDiagrams(root);
    root.remove();
    finish("ready");
    await drawn;
    // 検証
    expect(mermaidCalls).toEqual([]);
    expect(holder?.innerHTML).toBe("");
  });

  // ファイルツリーを図として描かない（正常系）
  test("render_diagrams_when_file_tree", async () => {
    // 準備
    mermaidCalls.length = 0;
    const root = document.createElement("div");
    root.innerHTML = [
      '<figure class="diagram"><div class="mermaid" data-source="flowchart LR"></div></figure>',
      '<div class="mdmark-tree" data-source="docs/\n└── A-1.mark.md"><ul class="mdmark-tree-list"><li>A-1.mark.md</li></ul></div>',
    ].join("");
    document.body.append(root);
    const tree = root.querySelector(".mdmark-tree")?.outerHTML;
    // 実行
    await renderDiagrams(root);
    // 検証
    expect(mermaidCalls).toEqual(["flowchart LR"]);
    expect(root.querySelector(".mdmark-tree")?.outerHTML).toBe(tree);
    expect(root.textContent).not.toContain("この図は表示できませんでした");
  });
});
