import { afterEach, describe, expect, test, vi } from "vitest";

import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { bodyDocPath, collectIncludeKeys, fetchWorkspaceText, loadIncludes, toWorkspacePath } from "@/shared/core/includes";

/** パスごとの本文を返却し、呼ばれたパスを記録する `load` を作る */
const recordingLoad = (texts: Record<string, string>) => {
  const calls: string[] = [];
  const load = (path: string): Promise<string | null> => {
    calls.push(path);
    return Promise.resolve(texts[path] ?? null);
  };
  return { load, calls };
};

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
  document.body.replaceChildren();
  resetEmbeddedDataForTest();
});

describe("bodyDocPath", () => {
  // body を直下からのパスにする（正常系）
  test.each([
    ["../docs/A-1.mark.md", "docs/A-1.mark.md"],
    ["../docs/sub/A-2.mark.md", "docs/sub/A-2.mark.md"],
  ])("body_doc_path %s", (body, expected) => {
    // 実行
    const result = bodyDocPath(body);
    // 検証
    expect(result).toBe(expected);
  });

  // 外部を指す body は null（正常系）
  test("body_doc_path_when_outside", () => {
    // 実行
    const result = bodyDocPath("../../x.md");
    // 検証
    expect(result).toBeNull();
  });
});

describe("collectIncludeKeys", () => {
  // 全体・見出し・行の範囲のマーカーのキーを集める（正常系）
  test("collect_include_keys", () => {
    // 準備
    const markdown = [
      "# 資料",
      '<!-- include: {"path": "../files/prompt.txt"} -->',
      '<!-- include: {"path": "parts/overview.mark.md"} -->',
      '<!-- include: {"path": "A-2.mark.md", "heading": "決め方"} -->',
      '<!-- include: {"path": "../files/prompt.txt", "lines": {"from": 3, "to": 3}} -->',
      "",
    ].join("\n");
    // 実行
    const result = collectIncludeKeys({ markdown, fromKey: "" });
    // 検証
    expect(result).toEqual(["../files/prompt.txt", "parts/overview.mark.md", "A-2.mark.md"]);
  });

  // 取り込んだファイルの中のマーカーはそのファイルのフォルダを基準にする（正常系）
  test("collect_include_keys_when_nested", () => {
    // 準備
    const markdown = '<!-- include: {"path": "../../files/prompt.txt"} -->\n';
    // 実行
    const result = collectIncludeKeys({ markdown, fromKey: "parts/overview.mark.md" });
    // 検証
    expect(result).toEqual(["../files/prompt.txt"]);
  });

  // コードの中のマーカーと読めない JSON は集めない（正常系）
  test("collect_include_keys_when_code", () => {
    // 準備
    const markdown = [
      "```markdown",
      '<!-- include: {"path": "in-fence.md"} -->',
      "```",
      '本文の `<!-- include: {"path": "inline.md"} -->` は書き方の例',
      "<!-- include: {path} -->",
      "",
    ].join("\n");
    // 実行
    const result = collectIncludeKeys({ markdown, fromKey: "" });
    // 検証
    expect(result).toEqual([]);
  });
});

describe("toWorkspacePath", () => {
  // キーを直下からのパスにする（正常系）
  test.each([
    ["../files/prompt.txt", "files/prompt.txt"],
    ["parts/overview.mark.md", "docs/parts/overview.mark.md"],
    ["A-2.mark.md", "docs/A-2.mark.md"],
  ])("to_workspace_path %s", (key, expected) => {
    // 実行
    const result = toWorkspacePath({ docPath: "docs/A-1.mark.md", key });
    // 検証
    expect(result).toBe(expected);
  });

  // 外部を指すキーは null（正常系）
  test("to_workspace_path_when_outside", () => {
    // 実行
    const result = toWorkspacePath({ docPath: "docs/A-1.mark.md", key: "../../outside.txt" });
    // 検証
    expect(result).toBeNull();
  });
});

describe("loadIncludes", () => {
  // 入れ子まで取得し、同じパスを 1 回だけ取得する（正常系）
  test("load_includes", async () => {
    // 準備
    const markdown = '<!-- include: {"path": "../files/prompt.txt"} -->\n<!-- include: {"path": "parts/overview.mark.md"} -->\n';
    const overview = '# 概要\n<!-- include: {"path": "../../files/prompt.txt"} -->\n<!-- include: {"path": "overview.mark.md"} -->\n';
    const { load, calls } = recordingLoad({ "files/prompt.txt": "プロンプト", "docs/parts/overview.mark.md": overview });
    // 実行
    const result = await loadIncludes({ markdown, docPath: "docs/A-1.mark.md", load });
    // 検証
    expect(result).toEqual({ "../files/prompt.txt": "プロンプト", "parts/overview.mark.md": overview });
    expect([...calls].sort()).toEqual(["docs/parts/overview.mark.md", "files/prompt.txt"]);
  });

  // 外部のパスは要求せず、取得できないパスは結果に入れない（正常系）
  test("load_includes_when_unavailable", async () => {
    // 準備
    const markdown = '<!-- include: {"path": "../files/missing.txt"} -->\n<!-- include: {"path": "../../outside.txt"} -->\n';
    const { load, calls } = recordingLoad({});
    // 実行
    const result = await loadIncludes({ markdown, docPath: "docs/A-1.mark.md", load });
    // 検証
    expect(result).toEqual({});
    expect(calls).toEqual(["files/missing.txt"]);
  });

  // マーカーが無ければ取得しない（正常系）
  test("load_includes_when_no_marker", async () => {
    // 準備
    const { load, calls } = recordingLoad({});
    // 実行
    const result = await loadIncludes({ markdown: "# 資料\n\n本文\n", docPath: "docs/A-1.mark.md", load });
    // 検証
    expect(result).toEqual({});
    expect(calls).toEqual([]);
  });
});

describe("fetchWorkspaceText", () => {
  // 200 の本文を返し、パスをセグメントごとにエンコードする（正常系）
  test("fetch_workspace_text", async () => {
    // 準備
    window.history.replaceState(null, "", "/w/ws1/");
    const fetchMock = vi.fn<(url: string) => Promise<Response>>(() => Promise.resolve(new Response("本文", { status: 200 })));
    vi.stubGlobal("fetch", fetchMock);
    // 実行
    const result = await fetchWorkspaceText("docs/資料.md");
    // 検証
    expect(result).toBe("本文");
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/w/ws1/text/docs/%E8%B3%87%E6%96%99.md");
  });

  // 200 以外とネットワークの失敗は null（正常系）
  test.each([
    ["404", () => Promise.resolve(new Response("", { status: 404 }))],
    ["413", () => Promise.resolve(new Response("", { status: 413 }))],
    ["network", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("fetch_workspace_text_when_not_ok %s", async (_name, respond) => {
    // 準備
    window.history.replaceState(null, "", "/w/ws1/");
    vi.stubGlobal("fetch", vi.fn(respond));
    // 実行
    const result = await fetchWorkspaceText("files/prompt.txt");
    // 検証
    expect(result).toBeNull();
  });

  // 配る書き出しでは埋め込みの記録の本文を返却し、要求しない（正常系）
  test("fetch_workspace_text_when_embedded", async () => {
    // 準備
    const element = document.createElement("script");
    element.type = "application/json";
    element.id = "mindmap-data";
    element.textContent = '{"settings":{},"include_texts":{"docs/資料.md":"本文"}}';
    document.body.append(element);
    const fetchMock = vi.fn<(url: string) => Promise<Response>>();
    vi.stubGlobal("fetch", fetchMock);
    // 実行
    const result = await fetchWorkspaceText("docs/資料.md");
    // 検証
    expect(result).toBe("本文");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
