import { notifyManager, type QueryClient } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { COMMENT_MATCH_IGNORE, SEARCH_SELECTION_ACTION } from "@/shared/adapters/mdmark-elements";
import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { TERM_TIP_ID } from "@/shared/core/body-links";
import { hideTermTip } from "@/shared/core/term-tips";
import { invalidatePreview } from "@/shared/hooks/preview-queries";

import { cancelVoice, readVoiceState, resetVoiceStore, startVoice } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";

import { completeLibrary, failLibraries, getLibrary, holdLibraries, releaseLibraries } from "@/testing/libraries";

import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

// 取り込み先のテキストの取得の差し替え（呼ばれたパスと返却する本文）
const { fetchWorkspaceText } = vi.hoisted(() => ({ fetchWorkspaceText: vi.fn<(path: string) => Promise<string | null>>() }));
vi.mock("@/shared/core/includes", async (original) => ({ ...(await original<object>()), fetchWorkspaceText }));
// 本文の見せ方の呼び出しを見張る（本物に引き渡す）
const { decorateCalls } = vi.hoisted(() => ({ decorateCalls: [] as { fold?: boolean }[] }));
vi.mock("@/shared/core/markdown-decorate", async (original) => {
  const actual = await original<typeof import("@/shared/core/markdown-decorate")>();
  return {
    ...actual,
    decorateMarkdown: (args: Parameters<typeof actual.decorateMarkdown>[0]) => {
      decorateCalls.push({ ...(args.fold === undefined ? {} : { fold: args.fold }) });
      actual.decorateMarkdown(args);
    },
  };
});

/** 取り込みのマーカーを持つ資料の本文を持つ検討事項 */
const includeRecord = () => { stubRecords({
    decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", body: "../docs/D-1.mark.md" }],
    bodies: { "../docs/D-1.mark.md": '<!-- include: {"path": "../files/prompt.txt"} -->\n' },
  }); };

const record = () => { stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", body: "docs/D-1.md" }], bodies: { "docs/D-1.md": "<h2>決め方</h2>" } }); };

/** 見出しと図を持つ検討事項（mdmark の差し替えは本文をそのまま HTML として入れるため、mdmark が描いた結果で持つ） */
const diagramRecord = () => { stubRecords({
    decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", body: "docs/D-1.md" }],
    bodies: { "docs/D-1.md": '<h2>決め方</h2><pre><code class="language-mermaid">flowchart LR</code></pre>\n<!-- ```mermaid -->' },
  }); };

/** 差分の表示で開く検討事項（選んだ時点の本文は「前の行」、今の本文は「今の行」） */
const diffRecord = () => { stubRecords({
    decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", body: "docs/D-1.md", history: [{ seq: 2, at: "2026-11-02T00:00:00+00:00", before: {}, body_diff: [{ line: 1, now: ["今の行"], before: ["前の行"] }] }] }],
    bodies: { "docs/D-1.md": "今の行\n" },
    changes: { last_seq: 2, sets: [{ id: "V-2", at: "2026-11-02T00:00:00+00:00", summary: "2 回目", until_seq: 2, added: [], changed: ["D-1"] }, { id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 1, added: [], changed: [] }], pending: { added: [], changed: [] } },
  }); };

/** 差分の表示で開く HTML の資料 */
const htmlDiffRecord = () => { stubRecords({
    docs: [{ id: "A-1", title: "A-1の題", status: "完成", body: "docs/A-1.html", history: [{ seq: 2, at: "2026-11-02T00:00:00+00:00", before: {}, body_diff: [{ line: 1, now: ["<p>今の行</p>"], before: ["<p>前の行</p>"] }] }] }],
    bodies: { "docs/A-1.html": "<p>今の行</p>\n" },
    changes: { last_seq: 2, sets: [{ id: "V-2", at: "2026-11-02T00:00:00+00:00", summary: "2 回目", until_seq: 2, added: [], changed: ["A-1"] }, { id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 1, added: [], changed: [] }], pending: { added: [], changed: [] } },
  }); };

/** mdmark の `mount` に渡った指定 */
type MountOptions = { el: HTMLElement; markdown: string; baseMarkdown?: string; diffMode?: string; diffSource?: { revisions: (docId: string) => Promise<unknown[]> }; includes?: Record<string, string>; documentKey?: string };

/** mdmark の `mount` を見張る */
const spyMount = () => vi.spyOn(getLibrary("mdmark") as { mount: (options: MountOptions) => unknown }, "mount");

/** mdmark の配布物の `render` で本文を描く（図と右側の目次は描かない）。配布物は大きいため、使用するテストの中で読み込む。`destroy` は本文の片付けで呼ぶ */
const useRenderedMdmark = async (destroy: () => void = () => undefined) => {
  const { renderedMdmark } = await import("@/testing/mdmark-render");
  const library = getLibrary("mdmark") as { mount: (options: MountOptions) => unknown; render?: unknown; collectMatches?: unknown };
  library.render = renderedMdmark.render;
  library.collectMatches = renderedMdmark.collectMatches;
  return vi.spyOn(library, "mount").mockImplementation((options) => {
    renderedMdmark.mount(options);
    return { destroy };
  });
};

/** 閉じる指定の見出しと段落を並べた本文 */
const closedBody = (...headings: string[]): string => headings.map((heading) => `## ${heading}\n<!-- section: {"open": false} -->\n\n${heading}の段落\n`).join("\n");

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  releaseLibraries();
  document.body.querySelector("#mindmap-data")?.remove();
  resetEmbeddedDataForTest();
  vi.unstubAllGlobals();
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
});

describe("BodyView", () => {
  // 録音中は本文の動画を再生させず、録音を終えたら戻す（正常系）
  test("body_view_when_media_blocked", async () => {
    // 準備
    stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", body: "docs/D-1.md" }], bodies: { "docs/D-1.md": '<video src="a.mp4" controls></video>' } });
    installFakeMedia();
    installFakeWakeLock();
    const { container } = renderRoute("/?tab=decisions&id=D-1");
    await waitFor(() => { expect(container.querySelector("[data-body-view] video")).not.toBeNull(); });
    // 実行
    await act(() => startVoice({ key: "D-1#", destination: { target: "D-1", loc: null }, view: "panel", label: "D-1 へのコメント", body: "", selection: { start: 0, end: 0 } }));
    await userEvent.click(await screen.findByRole("button", { name: "録音中のため再生できません" }));
    // 検証
    expect(container.querySelector("[data-body-view] video")?.hasAttribute("controls")).toBe(false);
    expect(readVoiceState().notice?.kind).toBe("playback-blocked");
    // 実行: 録音を取り消した
    act(() => { cancelVoice(); });
    // 検証
    await waitFor(() => { expect(screen.queryByRole("button", { name: "録音中のため再生できません" })).toBeNull(); });
    expect(screen.queryByRole("slider", { name: "再生位置" })).toBeNull();
    expect(container.querySelector("[data-body-view] video")?.hasAttribute("controls")).toBe(true);
  });

  // 見出しへスクロールする（正常系）
  test("body_view_when_heading", async () => {
    // 準備
    record();
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    Element.prototype.getClientRects = () => [{}] as unknown as DOMRectList;
    // 実行
    renderRoute("/?tab=decisions&id=D-1&h=%E6%B1%BA%E3%82%81%E6%96%B9");
    // 検証
    expect(await screen.findByRole("heading", { name: /決め方/ })).toBeInTheDocument();
    await waitFor(() => { expect(scroll).toHaveBeenCalled(); });
  });

  // 本文に無い見出し（正常系）
  test("body_view_when_heading_missing", async () => {
    // 準備
    record();
    // 実行
    renderRoute("/?tab=decisions&id=D-1&h=%E7%84%A1%E3%81%84");
    // 検証
    await waitFor(() => { expect(window.location.search).not.toContain("h="); });
  });

  // 原文の差分では見出しの指定を残し、描いた結果で本文に無い見出しの指定は外す（正常系）
  test.each([
    { view: "描いた結果", remains: false },
    { view: "原文の差分", remains: true },
  ])("body_view_when_heading_in_source_diff ($view)", async ({ view, remains }) => {
    // 準備
    diffRecord();
    const mount = spyMount();
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    await userEvent.click(await screen.findByRole("button", { name: view }));
    await waitFor(() => { expect(screen.getByRole("button", { name: view })).toHaveAttribute("aria-pressed", "true"); });
    act(() => {
      window.history.replaceState(null, "", "/?tab=decisions&id=D-1&diff=V-2&h=%E7%84%A1%E3%81%84");
      window.dispatchEvent(new PopStateEvent("popstate", { state: null }));
    });
    const drawn = mount.mock.calls.length;
    // 実行
    await userEvent.click(screen.getByRole("button", { name: view }));
    // 検証（描き直した後の描画の枠で確認を終える）
    await waitFor(() => { expect(mount.mock.calls.length).toBeGreaterThan(drawn); });
    await new Promise((resolve) => { requestAnimationFrame(() => { requestAnimationFrame(resolve); }); });
    await waitFor(() => { expect(new URLSearchParams(window.location.search).has("h")).toBe(remains); });
    mount.mockRestore();
  });

  // 描いた結果は比較元の Markdown で描く（正常系）
  test("body_view_when_diff_rendered", async () => {
    // 準備
    diffRecord();
    const mount = spyMount();
    // 実行
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    // 検証
    await waitFor(() => { expect(mount.mock.calls.some(([options]) => options.markdown === "今の行\n" && options.baseMarkdown?.includes("前の行") === true)).toBe(true); });
    mount.mockRestore();
  });

  // 原文の差分は取り出し元で描く（正常系）
  test("body_view_when_diff_source", async () => {
    // 準備
    diffRecord();
    const mount = spyMount();
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "原文の差分" }));
    // 検証
    await waitFor(() => { expect(mount.mock.calls.some(([options]) => options.diffMode === "open")).toBe(true); });
    const options = mount.mock.calls.filter(([call]) => call.diffMode === "open").at(-1)?.[0];
    expect(await options?.diffSource?.revisions("D-1")).toHaveLength(2);
    expect(screen.queryByRole("toolbar", { name: "変わった箇所" })).not.toBeInTheDocument();
    mount.mockRestore();
  });

  // 原文の差分を押し直すと描き直す（正常系）
  test("body_view_when_diff_source_pressed_again", async () => {
    // 準備
    diffRecord();
    const mount = spyMount();
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    const button = await screen.findByRole("button", { name: "原文の差分" });
    // 実行
    await userEvent.click(button);
    await userEvent.click(button);
    // 検証
    await waitFor(() => { expect(mount.mock.calls.filter(([options]) => options.diffMode === "open")).toHaveLength(2); });
    mount.mockRestore();
  });
  // 本文を、その本文へのレビュー中のコメントを持つ `<mdmark-comments>` の中に描く（正常系）
  test("body_view_when_comments", async () => {
    // 準備
    record();
    const items = [
      { id: "C-1", target: "D-1", loc: { kind: "body", quote: "決め方", prefix: "", suffix: "" }, body: "本文へ", thread: null, created: "2026-11-01T00:00:00+00:00" },
      { id: "C-2", target: "D-1", loc: { kind: "value", key: "lead", quote: "冒頭", prefix: "", suffix: "" }, body: "値へ", thread: null, created: "2026-11-01T00:00:00+00:00" },
      { id: "C-3", target: "D-2", loc: { kind: "body", quote: "決め方", prefix: "", suffix: "" }, body: "別の項目へ", thread: null, created: "2026-11-01T00:00:00+00:00" },
    ];
    server.use(http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })));
    // 実行
    const { container } = renderRoute("/?tab=decisions&id=D-1");
    // 検証
    const scope = await waitFor(() => {
      const found = container.querySelector<HTMLElement & { comments: { id: string }[]; externalForm: boolean; matchIgnore: string; selectionActions: unknown }>("[data-body-view] mdmark-comments");
      if (found === null || found.comments.length === 0) throw new Error("コメントがまだ無い");
      return found;
    });
    expect(scope.comments).toEqual([expect.objectContaining({ id: "C-1", quote: "決め方", body: "本文へ" })]);
    expect(scope.externalForm).toBe(true);
    expect(scope.matchIgnore).toBe(COMMENT_MATCH_IGNORE);
    expect(scope.selectionActions).toEqual([SEARCH_SELECTION_ACTION]);
    expect(scope).toHaveTextContent("決め方");
  });

  // 差分の表示では `<mdmark-comments>` で包まない（正常系）
  test("body_view_when_diff_without_comments", async () => {
    // 準備
    diffRecord();
    // 実行
    const { container } = renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    // 検証
    await screen.findByRole("button", { name: "原文の差分" });
    expect(container.querySelector("[data-body-view] mdmark-comments")).toBeNull();
  });

  // 取り込み先の本文を取得して mount に指定する（正常系）
  test("body_view_when_includes", async () => {
    // 準備
    includeRecord();
    fetchWorkspaceText.mockReset();
    fetchWorkspaceText.mockImplementation((path) => Promise.resolve(path === "files/prompt.txt" ? "本文" : null));
    const mount = spyMount();
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    // 検証
    await waitFor(() => { expect(mount.mock.calls.at(-1)?.[0].includes).toEqual({ "../files/prompt.txt": "本文" }); });
    expect(fetchWorkspaceText.mock.calls.map(([path]) => path)).toContain("files/prompt.txt");
    mount.mockRestore();
  });

  // 配る書き出しでは埋め込みの記録の取り込み先を描き、要求しない（正常系）
  test("body_view_when_embedded_include", async () => {
    // 準備
    const data = document.createElement("script");
    data.type = "application/json";
    data.id = "mindmap-data";
    data.textContent = JSON.stringify({
      ...RECORDS,
      decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", body: "../docs/D-1.mark.md" }],
      bodies: { "../docs/D-1.mark.md": '<!-- include: {"path": "../files/prompt.txt"} -->\n' },
      include_texts: { "files/prompt.txt": "取り込み先の本文" },
    });
    document.body.append(data);
    resetEmbeddedDataForTest();
    const actual = await vi.importActual<typeof import("@/shared/core/includes")>("@/shared/core/includes");
    fetchWorkspaceText.mockReset();
    fetchWorkspaceText.mockImplementation(actual.fetchWorkspaceText);
    const fetchMock = vi.fn<typeof fetch>(() => Promise.resolve(new Response("", { status: 404 })));
    vi.stubGlobal("fetch", fetchMock);
    const mount = spyMount();
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    // 検証
    await waitFor(() => { expect(mount.mock.calls.at(-1)?.[0].includes).toEqual({ "../files/prompt.txt": "取り込み先の本文" }); });
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining("/text/"), expect.anything());
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining("/text/"));
    mount.mockRestore();
  });

  // 取り込み先だけが書き換わると取り直して描き直す（正常系）
  test("body_view_when_include_target_rewritten", async () => {
    // 準備
    includeRecord();
    fetchWorkspaceText.mockReset();
    fetchWorkspaceText.mockImplementation(() => Promise.resolve("前の本文"));
    const mount = spyMount();
    const { queryClient } = renderRoute("/?tab=decisions&id=D-1");
    await waitFor(() => { expect(mount.mock.calls.at(-1)?.[0].includes).toEqual({ "../files/prompt.txt": "前の本文" }); });
    const fetched = fetchWorkspaceText.mock.calls.length;
    fetchWorkspaceText.mockImplementation(() => Promise.resolve("新しい本文"));
    // 実行
    await act(() => invalidatePreview(queryClient));
    // 検証
    await waitFor(() => { expect(mount.mock.calls.at(-1)?.[0].includes).toEqual({ "../files/prompt.txt": "新しい本文" }); });
    expect(fetchWorkspaceText.mock.calls.length).toBeGreaterThan(fetched);
    mount.mockRestore();
  });

  // 描いた結果の差分でもセクションを畳める（正常系）
  test("body_view_when_diff_rendered_folded", async () => {
    // 準備
    diffRecord();
    decorateCalls.length = 0;
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    // 検証（描いた結果）
    await waitFor(() => { expect(decorateCalls.length).toBeGreaterThan(0); });
    expect(decorateCalls.at(-1)?.fold).toBe(true);
    // 実行
    decorateCalls.length = 0;
    await userEvent.click(await screen.findByRole("button", { name: "原文の差分" }));
    // 検証（原文の差分）
    await waitFor(() => { expect(decorateCalls.length).toBeGreaterThan(0); });
    expect(decorateCalls.at(-1)?.fold).toBe(false);
  });

  // 本文の区画に入れてから描く（正常系）
  test("body_view_when_side_toc_host", async () => {
    // 準備
    record();
    const connected: boolean[] = [];
    const library = getLibrary("mdmark") as { mount: (options: MountOptions) => unknown };
    const original = library.mount.bind(library);
    const mount = vi.spyOn(library, "mount").mockImplementation((options) => {
      connected.push(options.el.isConnected);
      return original(options);
    });
    // 実行
    renderRoute("/?tab=decisions&id=D-1");
    // 検証
    await waitFor(() => { expect(connected.length).toBeGreaterThan(0); });
    expect(connected.at(-1)).toBe(true);
    mount.mockRestore();
  });

  // 図も差分も持たない本文は、mermaid と jsdiff を読み込み終えても描き直さず、開いた目次などの状態を保つ（正常系）
  test("body_view_when_unused_library_loaded", async () => {
    // 準備
    record();
    const mount = spyMount();
    holdLibraries(["mermaid", "jsdiff"]);
    renderRoute("/?tab=decisions&id=D-1");
    const heading = await screen.findByText("決め方");
    const drawn = mount.mock.calls.length;
    // 実行
    act(() => { releaseLibraries(); });
    // 検証
    expect(mount).toHaveBeenCalledTimes(drawn);
    expect(heading).toBeInTheDocument();
    mount.mockRestore();
  });

  // 図のライブラリを読み込み終えても、本文を描き直さず図だけを描く（正常系）
  test("body_view_when_diagram_library_loaded", async () => {
    // 準備
    diagramRecord();
    const mount = spyMount();
    holdLibraries(["mermaid"]);
    const { container } = renderRoute("/?tab=decisions&id=D-1");
    const heading = await screen.findByText("決め方");
    const drawn = mount.mock.calls.length;
    const holder = container.querySelector("div.mermaid");
    expect(holder).toBeEmptyDOMElement();
    // 実行
    act(() => { releaseLibraries(); });
    // 検証
    await waitFor(() => { expect(holder).not.toBeEmptyDOMElement(); });
    expect(mount).toHaveBeenCalledTimes(drawn);
    expect(heading).toBeInTheDocument();
    expect(holder).toBeInTheDocument();
  });

  // 差分のライブラリの読み込みの結果が決まってから、本文を 1 回で描く（正常系）
  test("body_view_when_diff_library_loading", async () => {
    // 準備
    diffRecord();
    const mount = spyMount();
    holdLibraries(["jsdiff"]);
    const { container } = renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    await waitFor(() => { expect(container.querySelector("[data-body-view]")).toBeInTheDocument(); });
    expect(mount).not.toHaveBeenCalled();
    expect(screen.queryByText(/読み込めなかったライブラリ/)).not.toBeInTheDocument();
    // 実行
    act(() => { releaseLibraries(); });
    // 検証
    await waitFor(() => { expect(mount).toHaveBeenCalled(); });
    expect(mount.mock.calls.filter(([options]) => options.baseMarkdown === "前の行\n")).toHaveLength(1);
  });

  // 待つライブラリがある間だけ、本文の代わりに読み込み中の表示を出す（正常系）
  test.each([
    { name: "mdmark", stub: record, url: "/?tab=decisions&id=D-1", held: "mdmark", waiting: true, switched: false, drawn: "決め方" },
    { name: "jsdiff_in_diff", stub: diffRecord, url: "/?tab=decisions&id=D-1&diff=V-2", held: "jsdiff", waiting: true, switched: true, drawn: "今の行" },
    { name: "jsdiff_in_html_diff", stub: htmlDiffRecord, url: "/?tab=docs&id=A-1&diff=V-2", held: "jsdiff", waiting: true, switched: false, drawn: "今の行" },
    { name: "jsdiff_without_diff", stub: record, url: "/?tab=decisions&id=D-1", held: "jsdiff", waiting: false, switched: false, drawn: "決め方" },
  ] as const)("body_view_when_library_waiting ($name)", async ({ stub, url, held, waiting, switched, drawn }) => {
    // 準備
    stub();
    holdLibraries([held]);
    // 実行
    const { container } = renderRoute(url);
    // 検証
    await waitFor(() => { expect(container.querySelector("[data-body-view]")).toBeInTheDocument(); });
    expect(container.querySelector('[data-body-view] [role="status"]') !== null).toBe(waiting);
    expect(screen.queryByRole("button", { name: "原文の差分" }) !== null).toBe(switched);
    // 実行
    act(() => { completeLibrary({ name: held, library: getLibrary(held) }); });
    // 検証
    await waitFor(() => {
      const body = container.querySelector("[data-body-view]");
      expect(`${body?.textContent ?? ""}${body?.querySelector("iframe")?.srcdoc ?? ""}`).toContain(drawn);
    });
    expect(container.querySelector('[data-body-view] [role="status"]')).toBeNull();
  });

  // 差分を計算しきれない本文では、切り替えを出さない（正常系）
  test.each([{ name: "rendered", label: "描いた結果" }, { name: "source", label: "原文の差分" }])("body_view_when_diff_too_large ($name)", async ({ label }) => {
    // 準備
    diffRecord();
    const mount = spyMount();
    holdLibraries(["jsdiff"]);
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    // 途中は切り替えがある
    await userEvent.click(await screen.findByRole("button", { name: label }));
    // 実行
    act(() => { completeLibrary({ name: "jsdiff", library: { ...(getLibrary("jsdiff") as object), diffLines: () => undefined } }); });
    // 検証
    expect(await screen.findByText(/差分を計算しきれませんでした/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "描いた結果" })).toBeNull();
    expect(screen.queryByRole("button", { name: "原文の差分" })).toBeNull();
    const calls = mount.mock.calls.filter(([options]) => options.markdown === "今の行\n");
    expect(calls).toHaveLength(1);
    expect(calls[0]?.[0].baseMarkdown).toBeUndefined();
    expect(calls[0]?.[0].diffSource).toBeUndefined();
  });

  // 見せ方を替えても、差分の計算をやり直さない（正常系）
  test("body_view_when_diff_view_switched", async () => {
    // 準備
    diffRecord();
    const library = getLibrary("jsdiff") as { diffLines: (...args: unknown[]) => unknown };
    const diffLines = vi.fn(library.diffLines);
    completeLibrary({ name: "jsdiff", library: { ...library, diffLines } });
    const mount = spyMount();
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "原文の差分" }));
    await userEvent.click(screen.getByRole("button", { name: "描いた結果" }));
    // 検証
    await waitFor(() => { expect(mount.mock.calls.filter(([options]) => options.markdown === "今の行\n")).toHaveLength(3); });
    expect(diffLines).toHaveBeenCalledTimes(1);
  });

  // 片方のライブラリが先に届いても、読み込み中の表示を外さない（正常系）
  test("body_view_when_one_library_arrives", async () => {
    // 準備
    diffRecord();
    const mount = spyMount();
    holdLibraries(["mdmark", "jsdiff"]);
    const { container } = renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    const status = await waitFor(() => {
      const found = container.querySelector('[data-body-view] [role="status"]');
      expect(found).not.toBeNull();
      return found;
    });
    // 実行
    act(() => { completeLibrary({ name: "mdmark", library: getLibrary("mdmark") }); });
    // 検証
    expect(container.querySelector('[data-body-view] [role="status"]')).toBe(status);
    expect(mount).not.toHaveBeenCalled();
  });

  // 差分のライブラリを読み込めない場合は、差分なしの本文を描く（異常系）
  test.each([{ name: "rendered", label: "描いた結果" }, { name: "source", label: "原文の差分" }])("body_view_when_diff_library_failed ($name)", async ({ label }) => {
    // 準備: 切り替えは待つ間のみ出るため、見せ方を選んでから失敗にする
    diffRecord();
    const mount = spyMount();
    holdLibraries(["jsdiff"]);
    renderRoute("/?tab=decisions&id=D-1&diff=V-2");
    await userEvent.click(await screen.findByRole("button", { name: label }));
    // 実行
    failLibraries(["jsdiff"]);
    act(() => { completeLibrary({ name: "jsdiff", library: null }); });
    // 検証
    expect(await screen.findByText(/本文と図の差分を表示できません/)).toBeInTheDocument();
    await waitFor(() => { expect(mount).toHaveBeenCalled(); });
    for (const [options] of mount.mock.calls) {
      expect(options.markdown).toBe("今の行\n");
      expect(options.baseMarkdown).toBeUndefined();
      expect(options.diffSource).toBeUndefined();
    }
    expect(screen.queryByRole("button", { name: "原文の差分" })).not.toBeInTheDocument();
  });

  // mdmark を読み込めない本文は、図のライブラリの読み込みの結果で通知の名前を変える（異常系）
  test("body_view_when_mdmark_failed_with_diagram", async () => {
    // 準備
    diagramRecord();
    failLibraries(["mdmark"]);
    holdLibraries(["mermaid"]);
    const { container } = renderRoute("/?tab=decisions&id=D-1");
    const notice = () => container.querySelector("[data-body-view] [role=alert]");
    await waitFor(() => { expect(notice()).toHaveTextContent("mdmark"); });
    expect(notice()).toHaveTextContent("mermaid");
    // 実行
    act(() => { completeLibrary({ name: "mermaid", library: {} }); });
    // 検証
    await waitFor(() => { expect(notice()).not.toHaveTextContent("mermaid"); });
    expect(notice()).toHaveTextContent("mdmark");
  });

  // 外部の資料の HTML の本文は、記録の取得の external_docs のマーカー付きの本文で描く（正常系）
  test("body_view_when_external", async () => {
    // 準備
    stubRecords({
      docs: [{ id: "A-1", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "docs/s.html" } }],
      external_docs: { "A-1": { status: "ok", missing: null, body: "<p>配信元の本文</p>", marked_body: '<p data-line="1" data-line-end="1">配信元の本文</p>' } },
    });
    // 実行
    const { container } = renderRoute("/?tab=docs&id=A-1");
    // 検証
    await waitFor(() => { expect(container.querySelector<HTMLIFrameElement>("[data-body-view] iframe")?.srcdoc).toContain('data-line="1"'); });
  });

  // 変換で表示する外部の資料は、記録の取得の external_docs の本文を Markdown として描く（正常系）
  test("body_view_when_converted_external", async () => {
    // 準備
    const mount = spyMount();
    stubRecords({
      docs: [{ id: "A-1", title: "外部の資料", status: "下書き", external: { source: "ext", ref: "develop", path: "content/prompts/p1.yaml" } }],
      external_docs: { "A-1": { status: "ok", missing: null, body: "# プロンプト 1\n", marked_body: null, body_format: "converted", conversion_error: null } },
    });
    // 実行
    const { container } = renderRoute("/?tab=docs&id=A-1");
    // 検証
    await waitFor(() => { expect(mount.mock.calls.at(-1)?.[0].markdown).toBe("# プロンプト 1\n"); });
    expect(container.querySelector("[data-body-view] iframe")).toBeNull();
    mount.mockRestore();
  });

  // 閉じる指定の見出しを閉じて描き、`h` の見出しは開く（正常系）
  test("body_view_when_section_closed", async () => {
    // 準備
    await useRenderedMdmark();
    stubRecords({ docs: [{ id: "A-1", title: "A-1の題", body: "../docs/A-1.mark.md" }], bodies: { "../docs/A-1.mark.md": closedBody("記録", "補足") } });
    // 実行
    renderRoute(`/?tab=docs&id=A-1&h=${encodeURIComponent("補足")}`);
    // 検証
    expect(await screen.findByRole("button", { name: "記録を開閉" })).toHaveAttribute("aria-expanded", "false");
    await waitFor(() => expect(screen.getByRole("button", { name: "補足を開閉" })).toHaveAttribute("aria-expanded", "true"));
  });

  // 差分を表示していない本文のみ、状態のキーと開閉の記録を使用する（正常系）
  test.each([
    { name: "no_diff", url: "/?tab=docs&id=A-1", documentKey: "A-1", expanded: "true" },
    { name: "unchanged_in_diff", url: "/?tab=docs&id=A-1&diff=V-2", documentKey: undefined, expanded: "false" },
  ])("body_view_when_state_kept ($name)", async ({ url, documentKey, expanded }) => {
    // 準備
    const mount = await useRenderedMdmark();
    sessionStorage.setItem("mindmap-body-sections", JSON.stringify({ "A-1": { 記録: { open: true, marker: "closed" } } }));
    stubRecords({
      docs: [{ id: "A-1", title: "A-1の題", body: "../docs/A-1.mark.md" }],
      bodies: { "../docs/A-1.mark.md": closedBody("記録") },
      changes: { last_seq: 2, sets: [{ id: "V-2", at: "2026-11-02T00:00:00+00:00", summary: "2 回目", until_seq: 2, added: [], changed: [] }, { id: "V-1", at: "2026-11-01T00:00:00+00:00", summary: "1 回目", until_seq: 1, added: [], changed: [] }], pending: { added: [], changed: [] } },
    });
    // 実行
    renderRoute(url);
    // 検証
    expect(await screen.findByRole("button", { name: "記録を開閉" })).toHaveAttribute("aria-expanded", expanded);
    expect(mount.mock.lastCall?.[0].documentKey).toBe(documentKey);
  });
});

describe("BodyView の再描画の条件", () => {
  const MARKDOWN_BODY = "D-1 と D-2 と 下書き箱 を確認\n";
  const DECISION = { id: "D-1", title: "前の題", status: "未決定" };
  /** 本文を持つ資料 A-1 と検討事項を持つ記録 */
  const markdownRecords = (patch: Record<string, unknown> = {}): Record<string, unknown> => ({
    docs: [{ id: "A-1", title: "A-1の題", status: "下書き", body: "../docs/A-1.mark.md" }],
    decisions: [DECISION, { id: "D-9", title: "別の項目", status: "未決定" }],
    bodies: { "../docs/A-1.mark.md": MARKDOWN_BODY },
    ...patch,
  });
  const htmlRecords = (patch: Record<string, unknown> = {}): Record<string, unknown> => ({
    docs: [{ id: "A-1", title: "A-1の題", status: "下書き", body: "docs/A-1.html" }],
    decisions: [DECISION, { id: "D-9", title: "別の項目", status: "未決定" }],
    bodies: { "docs/A-1.html": "<p>本文</p>" },
    marked_bodies: { "docs/A-1.html": '<p data-line="1">本文</p>' },
    ...patch,
  });
  /** 記録とスレッドを再取得し、画面に反映されるまで待つ（取得の完了は、`notifyManager` が後から画面に通知するため、先に予約された通知が済むのを待つ） */
  const refetch = (queryClient: QueryClient) =>
    act(async () => {
      await invalidatePreview(queryClient);
      await new Promise<void>((resolve) => { notifyManager.schedule(resolve); });
    });
  /** 資料 A-1 を開き、本文の要素が描かれるまで待つ */
  const open = async (selector: string) => {
    const view = renderRoute("/?tab=docs&id=A-1");
    const element = await waitFor(() => {
      const found = view.container.querySelector<HTMLElement>(`[data-body-view] ${selector}`);
      if (found === null) throw new Error("本文がまだ無い");
      return found;
    });
    return { ...view, element };
  };

  // 本文が参照しない記録・スレッド・操作の関数の変更では描き直さない（正常系）
  test.each([
    { name: "markdown", records: markdownRecords, selector: "a[data-id='D-1']" },
    { name: "html", records: htmlRecords, selector: "iframe" },
  ])("body_view_when_unrelated_changed ($name)", async ({ name, records, selector }) => {
    // 準備
    const mount = await useRenderedMdmark();
    stubRecords(records());
    const { queryClient, element } = await open(selector);
    const drawn = mount.mock.calls.length;
    // 実行
    stubRecords(records({ decisions: [DECISION, { id: "D-9", title: "変えた後の別の項目", status: "決定済み" }] }));
    server.use(http.get("*/api/threads", () => HttpResponse.json({ threads: [{ id: "TH-9", summary: "別のスレッド", status: "open", posts: [{ id: "TH-9-1", at: "2026-11-01T00:00:00+00:00", from: "ai", body: "書き込み" }] }] })));
    await refetch(queryClient);
    // 検証
    expect(element).toBeInTheDocument();
    expect(mount.mock.calls).toHaveLength(drawn);
    if (name === "markdown") {
      await userEvent.click(element);
      await waitFor(() => { expect(new URLSearchParams(window.location.search).get("id")).toBe("D-1"); });
    }
  });

  // 本文が参照するものが変わると描き直し、前の本文を片付ける（正常系）
  test.each([
    { name: "item_added", records: markdownRecords, patch: { decisions: [DECISION, { id: "D-2", title: "追加", status: "未決定" }] }, first: "p", changed: "a[data-id='D-2']", destroyed: 1 },
    { name: "term_added", records: markdownRecords, patch: { terms: [{ id: "G-1", title: "下書き箱", meaning: "意味" }] }, first: "p", changed: "a.term", destroyed: 1 },
    { name: "html_marked", records: htmlRecords, patch: { marked_bodies: { "docs/A-1.html": '<p data-line="2">本文</p>' } }, first: "iframe", changed: "iframe[srcdoc*='data-line=\"2\"']", destroyed: 0 },
  ])("body_view_when_reference_changed ($name)", async ({ records, patch, first, changed, destroyed }) => {
    // 準備
    const destroy = vi.fn();
    await useRenderedMdmark(destroy);
    stubRecords(records());
    const { container, queryClient, element } = await open(first);
    destroy.mockClear();
    // 実行
    stubRecords(records(patch));
    await refetch(queryClient);
    // 検証
    await waitFor(() => { expect(container.querySelector(`[data-body-view] ${changed}`)).not.toBeNull(); });
    expect(element).not.toBeInTheDocument();
    expect(destroy).toHaveBeenCalledTimes(destroyed);
  });

  // タイトルのみの変更はツールチップに出す（正常系）
  test("body_view_when_title_changed", async () => {
    // 準備
    const mount = await useRenderedMdmark();
    stubRecords(markdownRecords());
    const { queryClient, element } = await open("a[data-id='D-1']");
    const drawn = mount.mock.calls.length;
    // 実行
    stubRecords(markdownRecords({ decisions: [{ ...DECISION, title: "変えた後の題" }] }));
    await refetch(queryClient);
    fireEvent.mouseOver(element);
    const tip = document.getElementById(TERM_TIP_ID)?.textContent;
    hideTermTip(true);
    // 検証
    expect(mount.mock.calls).toHaveLength(drawn);
    expect(tip).toContain("変えた後の題");
  });

  // 閉じると本文を片付ける（正常系）
  test("body_view_when_closed", async () => {
    // 準備
    const destroy = vi.fn();
    await useRenderedMdmark(destroy);
    stubRecords(markdownRecords());
    const { unmount } = await open("p");
    destroy.mockClear();
    // 実行
    unmount();
    // 検証
    expect(destroy).toHaveBeenCalledTimes(1);
  });
});
