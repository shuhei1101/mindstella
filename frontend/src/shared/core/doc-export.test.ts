import { afterEach, describe, expect, onTestFinished, test, vi } from "vitest";

import { setMdmarkSettings } from "@/shared/adapters/libraries";
import { buildDocExport, buildDocHtml, embeddedFileRefs, fetchWorkspaceFile, stripEmbeddedHtml } from "@/shared/core/doc-export";
import { buildIndex, type Item, type MindmapData } from "@/shared/core/records";
import { buildStoredZip, type ZipEntry } from "@/shared/core/zip-store";

vi.mock("@/shared/core/zip-store", () => ({ buildStoredZip: vi.fn(() => Promise.resolve(new Blob(["zip"]))) }));

/** 記録が空の索引 */
const emptyIndex = () => buildIndex({ decisions: [], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] } } as unknown as MindmapData);

/** 書き出す資料 */
const DOC_ITEM: Item = { id: "A-1", title: "題", created: "2026-11-01", updated: "2026-11-01" };

/** 資料の書き出しに共通の引数 */
const exportArgs = { item: DOC_ITEM, assets: { css: "", js: "" }, now: new Date(2026, 10, 29) };

/** 名前ごとに決めた中身を返し、呼ばれた名前を記録する fetchFile */
const fakeFetch = (files: Record<string, string>) => {
  const called: string[] = [];
  const fetchFile = (name: string): Promise<Blob | null> => {
    called.push(name);
    return Promise.resolve(name in files ? new Blob([files[name] ?? ""]) : null);
  };
  return { fetchFile, called };
};

/** buildStoredZip が受けた並び */
const zipEntries = (): ZipEntry[] => vi.mocked(buildStoredZip).mock.calls[0]?.[0].entries as ZipEntry[];

afterEach(() => {
  vi.mocked(buildStoredZip).mockClear();
  vi.unstubAllGlobals();
});

describe("buildDocHtml", () => {
  // 本文と中身を持つ（正常系）
  test("build_doc_html", async () => {
    // 準備
    const empty = { decisions: [], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] } } as unknown as MindmapData;
    const html = buildDocHtml({ item: DOC_ITEM, source: "本文の文", index: buildIndex(empty), assets: { css: ".a{}", js: "var a;" } });
    const parsed = new DOMParser().parseFromString(html, "text/html");
    document.body.replaceChildren(...[...parsed.body.children].filter((element) => !element.matches("script:not([type])")).map((element) => document.importNode(element, true)));
    // jsdom は Blob の URL の import() を持たないため、起動のスクリプトの読み込みを、mount の引数を記録する代わりに置き換えて実行する
    const boot = [...parsed.querySelectorAll("script:not([type])")].map((script) => script.textContent).join("\n");
    const mounted: unknown[][] = [];
    (globalThis as unknown as { recordMount: (...args: unknown[]) => void }).recordMount = (...args) => mounted.push(args);
    const stub = "({ mount: (...args) => { globalThis.recordMount(...args); } })";
    const created = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:doc-mdmark");
    const revoked = vi.spyOn(URL, "revokeObjectURL").mockReturnValue(undefined);
    // 実行
    await ((0, eval)(boot.replace("await import(url)", stub)) as Promise<void>);
    // 検証
    expect(html).toContain("本文の文");
    expect(html).toContain(".a{}");
    expect(html).toContain("var a;");
    expect(mounted).toEqual([[expect.objectContaining({ el: document.getElementById("doc"), markdown: "本文の文" })]]);
    created.mockRestore();
    revoked.mockRestore();
    document.body.replaceChildren();
  });

  // 取り込み先の本文を記録に入れて mount に指定する（正常系）
  test("build_doc_html_when_includes", async () => {
    // 準備
    const empty = { decisions: [], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] } } as unknown as MindmapData;
    const includes = { "../files/prompt.txt": "取り込み先の本文" };
    const html = buildDocHtml({ item: DOC_ITEM, source: '<!-- include: {"path": "../files/prompt.txt"} -->', index: buildIndex(empty), assets: { css: "", js: "" }, includes });
    const parsed = new DOMParser().parseFromString(html, "text/html");
    document.body.replaceChildren(...[...parsed.body.children].filter((element) => !element.matches("script:not([type])")).map((element) => document.importNode(element, true)));
    // jsdom は Blob の URL の import() を持たないため、起動のスクリプトの読み込みを、mount の引数を記録する代わりに置き換えて実行する
    const boot = [...parsed.querySelectorAll("script:not([type])")].map((script) => script.textContent).join("\n");
    const mounted: unknown[] = [];
    (globalThis as unknown as { recordMount: (options: unknown) => void }).recordMount = (options) => mounted.push(options);
    const stub = "({ mount: (options) => { globalThis.recordMount(options); } })";
    const created = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:doc-mdmark");
    const revoked = vi.spyOn(URL, "revokeObjectURL").mockReturnValue(undefined);
    // 実行
    await ((0, eval)(boot.replace("await import(url)", stub)) as Promise<void>);
    // 検証
    const data = JSON.parse(parsed.getElementById("doc-data")?.textContent ?? "null") as { includes: Record<string, string> };
    expect(data.includes).toEqual({ "../files/prompt.txt": "取り込み先の本文" });
    expect(mounted).toEqual([expect.objectContaining({ includes: { "../files/prompt.txt": "取り込み先の本文" } })]);
    created.mockRestore();
    revoked.mockRestore();
    document.body.replaceChildren();
  });

  // 高さの上限を書き出す（正常系）
  test.each([
    { name: "specified", settings: { media: { "max-height": "30%" } }, expected: "30%" },
    { name: "default", settings: {}, expected: "40%" },
  ])("build_doc_html_when_media_max_height ($name)", ({ settings, expected }) => {
    // 準備
    setMdmarkSettings({ settings, ref: undefined });
    onTestFinished(() => { setMdmarkSettings({ settings: undefined, ref: undefined }); });
    // 実行
    const html = buildDocHtml({ item: exportArgs.item, source: "本文", index: emptyIndex(), assets: { css: "", js: "" } });
    // 検証
    const parsed = new DOMParser().parseFromString(html, "text/html");
    const data = JSON.parse(parsed.getElementById("doc-data")?.textContent ?? "null") as { media: unknown };
    const boot = [...parsed.querySelectorAll("script:not([type])")].map((script) => script.textContent).join("\n");
    expect(data.media).toEqual({ "max-height": expected });
    expect(boot).toContain("media: data.media");
  });

  // 書き出した HTML は外部のリンクを新規タブで開く（正常系）
  test("build_doc_html_external_links", async () => {
    // 準備
    const empty = { decisions: [], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] } } as unknown as MindmapData;
    const html = buildDocHtml({ item: DOC_ITEM, source: "本文", index: buildIndex(empty), assets: { css: "", js: "" } });
    const parsed = new DOMParser().parseFromString(html, "text/html");
    document.body.replaceChildren(...[...parsed.body.children].filter((element) => !element.matches("script:not([type])")).map((element) => document.importNode(element, true)));
    // jsdom は Blob の URL の import() を持たないため、起動のスクリプトの読み込みを、外部と項目の ID のリンクを描く mount の代わりに置き換えて実行する
    const boot = [...parsed.querySelectorAll("script:not([type])")].map((script) => script.textContent).join("\n");
    const stub = '({ mount: ({ el }) => { el.innerHTML = \'<a href="https://example.com/">外部</a><a href="#id=D-1">D-1</a>\'; } })';
    const created = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:doc-mdmark");
    const revoked = vi.spyOn(URL, "revokeObjectURL").mockReturnValue(undefined);
    // 実行
    await ((0, eval)(boot.replace("await import(url)", stub)) as Promise<void>);
    // 検証
    const external = document.querySelector('a[href="https://example.com/"]');
    const internal = document.querySelector('a[href="#id=D-1"]');
    expect(external?.getAttribute("target")).toBe("_blank");
    expect(external?.getAttribute("rel")).toBe("noopener noreferrer");
    expect(internal?.hasAttribute("target")).toBe(false);
    created.mockRestore();
    revoked.mockRestore();
    document.body.replaceChildren();
  });
});

describe("stripEmbeddedHtml", () => {
  // 範囲を除く（正常系）
  test("strip_embedded_html", () => {
    expect(stripEmbeddedHtml("前\n<!-- html -->\n<div>中</div>\n<!-- /html -->\n後\n")).not.toContain("<div>中</div>");
  });
});

describe("embeddedFileRefs", () => {
  // コードと埋め込んだ HTML の外の ../files/ だけを書いた順に拾う（正常系）
  test("embedded_file_refs", () => {
    // 準備
    const source = [
      "![a](../files/shot.png)",
      "",
      "![b](../files/clip.mp4#t=3)",
      "",
      "![a2](../files/shot.png)",
      "",
      "```",
      "![c](../files/x.mp4)",
      "```",
      "",
      "<!-- html -->",
      "```html",
      '<img src="../files/y.png">',
      "```",
      "<!-- /html -->",
      "",
      "![d](https://example.com/y.png)",
      "",
    ].join("\n");
    // 実行
    const result = embeddedFileRefs(source);
    // 検証
    expect(result).toEqual(["../files/shot.png", "../files/clip.mp4#t=3"]);
  });
});

describe("buildDocExport", () => {
  // 画像を埋め、動画を zip に入れる（正常系）
  test("build_doc_export_with_media", async () => {
    // 準備
    const { fetchFile } = fakeFetch({ "shot.png": "png", "clip.mp4": "mp4" });
    // 実行
    const result = await buildDocExport({ ...exportArgs, source: "![a](../files/shot.png)\n\n![b](../files/clip.mp4)\n", index: emptyIndex(), fetchFile });
    // 検証
    expect(result).toMatchObject({ ok: true, name: "A-1.zip" });
    const entries = zipEntries();
    expect(entries.map((entry) => entry.name)).toEqual(["A-1.html", "A-1_files/clip.mp4"]);
    const html = await entries.at(0)?.data.text();
    expect(html).toContain("data:image/png;base64,");
    expect(html).toContain("./A-1_files/clip.mp4");
    expect(html).not.toContain("../files/");
  });

  // `<…>` で囲んだパスとタイトル付きのパスも、囲みとタイトルを残してパスだけを置き換える（正常系）
  test("build_doc_export_wrapped_and_titled", async () => {
    // 準備
    const { fetchFile } = fakeFetch({ "a b.mp4": "mp4", "shot.png": "png" });
    // 実行
    await buildDocExport({ ...exportArgs, source: '![録画](<../files/a b.mp4>)\n\n![図](../files/shot.png "説明")\n', index: emptyIndex(), fetchFile });
    // 検証
    const html = (await zipEntries().at(0)?.data.text()) ?? "";
    const data = JSON.parse(/<script type="application\/json" id="doc-data">([\s\S]*?)<\/script>/.exec(html)?.[1] ?? "{}") as { source: string };
    expect(data.source).toBe('![録画](<./A-1_files/a b.mp4>)\n\n![図](data:image/png;base64,cG5n "説明")\n');
  });

  // 動画・音声が無ければ 1 枚の HTML（正常系）
  test.each([
    { name: "images_only", source: "![a](../files/shot.png)\n", embedded: false },
    { name: "no_files", source: "本文だけ\n", embedded: false },
    { name: "distributed_export", source: "![b](../files/clip.mp4)\n", embedded: true },
  ])("build_doc_export_without_media $name", async ({ source, embedded }) => {
    // 準備
    const { fetchFile, called } = fakeFetch({ "shot.png": "png", "clip.mp4": "mp4" });
    // 実行
    const result = await buildDocExport({ ...exportArgs, source, index: emptyIndex(), fetchFile: embedded ? null : fetchFile });
    // 検証
    expect(result).toMatchObject({ ok: true, name: "A-1.html" });
    expect(buildStoredZip).not.toHaveBeenCalled();
    expect(called.includes("clip.mp4")).toBe(false);
  });

  // SVG の画像を埋める（正常系）
  test("build_doc_export_with_svg", async () => {
    // 準備
    const { fetchFile } = fakeFetch({ "shape.svg": '<svg xmlns="http://www.w3.org/2000/svg"/>' });
    // 実行
    const result = await buildDocExport({ ...exportArgs, source: "![構成図](../files/shape.svg)\n", index: emptyIndex(), fetchFile });
    // 検証
    expect(result).toMatchObject({ ok: true, name: "A-1.html" });
    const html = await (result as { blob: Blob }).blob.text();
    expect(html).toContain("data:image/svg+xml;base64,");
    expect(html).not.toContain("../files/");
  });

  // 取れないファイルを全て返し、何も組み立てない（異常系）
  test("build_doc_export_when_missing", async () => {
    // 準備
    const { fetchFile } = fakeFetch({ "shot.png": "png" });
    // 実行
    const result = await buildDocExport({
      ...exportArgs,
      source: "![a](../files/missing.mp4)\n\n![b](../files/shot.png)\n\n![c](../files/voice.mp3)\n",
      index: emptyIndex(),
      fetchFile,
    });
    // 検証
    expect(result).toEqual({ ok: false, missing: ["../files/missing.mp4", "../files/voice.mp3"] });
    expect(buildStoredZip).not.toHaveBeenCalled();
  });

  // 同じファイルを #t= 違いで 2 回指しても 1 回だけ取り、zip に 1 件だけ入れる（正常系）
  test("build_doc_export_same_file_twice", async () => {
    // 準備
    const { fetchFile, called } = fakeFetch({ "clip.mp4": "mp4" });
    // 実行
    await buildDocExport({ ...exportArgs, source: "![a](../files/clip.mp4#t=3)\n\n![b](../files/clip.mp4#t=10)\n", index: emptyIndex(), fetchFile });
    // 検証
    expect(called).toEqual(["clip.mp4"]);
    const entries = zipEntries();
    expect(entries.map((entry) => entry.name)).toEqual(["A-1.html", "A-1_files/clip.mp4"]);
    const html = await entries.at(0)?.data.text();
    expect(html).toContain("./A-1_files/clip.mp4#t=3");
    expect(html).toContain("./A-1_files/clip.mp4#t=10");
  });

  // デコードできないパスは取れないパスにする（異常系）
  test("build_doc_export_when_undecodable", async () => {
    // 準備
    const { fetchFile, called } = fakeFetch({});
    // 実行
    const result = await buildDocExport({ ...exportArgs, source: "![a](../files/100%.mp4)\n", index: emptyIndex(), fetchFile });
    // 検証
    expect(result).toEqual({ ok: false, missing: ["../files/100%.mp4"] });
    expect(called).toEqual([]);
  });
});

describe("fetchWorkspaceFile", () => {
  // 200 なら中身、404 と通信の失敗は null（正常系）
  test.each([
    { name: "ok", respond: () => Promise.resolve(new Response("mp4", { status: 200 })), found: true },
    { name: "not_found", respond: () => Promise.resolve(new Response("", { status: 404 })), found: false },
    { name: "network_error", respond: () => Promise.reject(new TypeError("failed")), found: false },
  ])("fetch_workspace_file $name", async ({ respond, found }) => {
    // 準備
    const requested: string[] = [];
    vi.stubGlobal("fetch", (url: string) => {
      requested.push(url);
      return respond();
    });
    window.history.replaceState(null, "", "/w/mindstella-a-123456/");
    // 実行
    const result = await fetchWorkspaceFile("打ち合わせ/clip.mp4");
    // 検証
    expect(requested).toEqual(["/w/mindstella-a-123456/files/%E6%89%93%E3%81%A1%E5%90%88%E3%82%8F%E3%81%9B/clip.mp4"]);
    expect(result !== null).toBe(found);
  });
});
