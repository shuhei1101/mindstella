import { fireEvent, render, waitFor } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { PostBody } from "@/shared/components/post-body";
import classes from "@/shared/components/post-body.module.css";
import { TERM_TIP_ID } from "@/shared/core/body-links";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { hideTermTip } from "@/shared/core/term-tips";

const { useLibrary, renderMarkdown, destroyMarkdown } = vi.hoisted(() => ({ useLibrary: vi.fn(), renderMarkdown: vi.fn(), destroyMarkdown: vi.fn() }));
vi.mock("@/shared/adapters/libraries", () => ({ useLibrary }));
vi.mock("@/shared/core/body-links", async (importOriginal) => ({ ...(await importOriginal<object>()), renderMarkdown, destroyMarkdown, renderDiagrams: vi.fn() }));

describe("PostBody", () => {
  // 表を横スクロールの入れ物で包み、本文の入れ物は幅を詰められる（正常系）
  test("post_body_when_wide_table", async () => {
    // 準備
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.className = "md md-value";
      root.innerHTML = "<p>段落</p><table><tr><td>a</td><td>b</td></tr></table>";
      return root;
    });
    // 実行
    const { container } = render(<PostBody body={"段落\n\n| a | b |\n| - | - |"} />);
    // 検証
    await waitFor(() => { expect(container.querySelector("table")).not.toBeNull(); });
    const table = container.querySelector("table");
    expect(table?.parentElement).toHaveClass("post-table-scroll");
    expect(container.querySelector("[data-part=body]")).toHaveClass(classes.rendered);
  });

  // 図のライブラリを読み込み終えても、本文を描き直さない（正常系）
  test("post_body_when_diagram_library_loaded", async () => {
    // 準備
    let mermaid = "loading";
    useLibrary.mockImplementation((name: string) => ({ status: name === "mermaid" ? mermaid : "ready", library: {} }));
    renderMarkdown.mockReset();
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.innerHTML = "<p>段落</p>";
      return root;
    });
    const { container, rerender } = render(<PostBody body="段落" />);
    await waitFor(() => { expect(container.querySelector("p")).not.toBeNull(); });
    const paragraph = container.querySelector("p");
    // 実行
    mermaid = "ready";
    rerender(<PostBody body="段落" className="again" />);
    // 検証
    expect(renderMarkdown).toHaveBeenCalledTimes(1);
    expect(paragraph).toBeInTheDocument();
  });

  // 操作の関数が替わっても本文を描き直さず、押したときに最新の関数を呼ぶ（正常系）
  test("post_body_when_callback_changed", async () => {
    // 準備
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockReset();
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.innerHTML = "<p>D-1 を確認</p>";
      return root;
    });
    const titles = () => "D-1の題";
    const changeSets = () => null;
    const before = vi.fn();
    const after = vi.fn();
    const { container, rerender } = render(<PostBody body="D-1 を確認" titles={titles} changeSets={changeSets} onOpenItem={before} onOpenChangeSet={vi.fn()} onOpenThread={vi.fn()} />);
    await waitFor(() => { expect(container.querySelector("button")).not.toBeNull(); });
    const button = container.querySelector("button");
    // 実行
    rerender(<PostBody body="D-1 を確認" titles={titles} changeSets={changeSets} onOpenItem={after} onOpenChangeSet={vi.fn()} onOpenThread={vi.fn()} />);
    button?.click();
    // 検証
    expect(renderMarkdown).toHaveBeenCalledTimes(1);
    expect(button).toBeInTheDocument();
    expect(before).not.toHaveBeenCalled();
    expect(after).toHaveBeenCalledWith("D-1");
  });

  /** 本文が参照する記録とスレッド */
  type Records = { titles: Record<string, string>; changeSets: Record<string, string>; posts: string[] };
  const RECORDS: Records = { titles: { "D-1": "前の題" }, changeSets: { "C-1": "1 回目" }, posts: ["TH-1-1"] };
  /** 記録とスレッドから新規に作った検索の関数と索引（索引が変わるたびに替わる props） */
  const propsOf = ({ titles, changeSets, posts }: Records) => ({
    titles: (id: string) => titles[id] ?? null,
    changeSets: (id: string) => changeSets[id] ?? null,
    threadTitles: (id: string) => (id === "TH-1" ? { title: "スレッド", posts } : null),
    index: buildIndex({ decisions: Object.entries(titles).map(([id, title]) => ({ id, title, status: "未決定" })), tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] } } as unknown as MindmapData),
  });
  /** 本文を段落の中の HTML として描く */
  const drawBody = (html: string): void => {
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    destroyMarkdown.mockReset();
    renderMarkdown.mockReset();
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.innerHTML = `<p>${html}</p>`;
      return root;
    });
  };

  // 本文が参照しない記録とスレッドの変更では描き直さない（正常系）
  test("post_body_when_unrelated_changed", () => {
    // 準備
    drawBody('D-1 と TH-1 と <a href="#diff=C-1">まとまり</a>');
    const body = "D-1 と TH-1 と [まとまり](#diff=C-1)";
    const { container, rerender } = render(<PostBody body={body} {...propsOf(RECORDS)} />);
    const button = container.querySelector<HTMLElement>("button[data-id='D-1']");
    // 実行
    rerender(<PostBody body={body} {...propsOf({ ...RECORDS, titles: { "D-1": "変えた後の題", "D-9": "別の項目" } })} />);
    if (button !== null) fireEvent.mouseOver(button);
    const tip = document.getElementById(TERM_TIP_ID)?.textContent;
    hideTermTip(true);
    // 検証
    expect(renderMarkdown).toHaveBeenCalledTimes(1);
    expect(button).toBeInTheDocument();
    expect(tip).toContain("変えた後の題");
  });

  // 本文が参照するものが変わると描き直し、前の本文を片付ける（正常系）
  test.each([
    { name: "item_added", body: "D-2 を確認", html: "D-2 を確認", patch: { titles: { "D-1": "前の題", "D-2": "追加" } }, selector: "button[data-id='D-2']" },
    { name: "post_added", body: "TH-1-2 を確認", html: "TH-1-2 を確認", patch: { posts: ["TH-1-1", "TH-1-2"] }, selector: "button[data-post='TH-1-2']" },
    { name: "summary_changed", body: "[まとまり](#diff=C-1)", html: '<a href="#diff=C-1">まとまり</a>', patch: { changeSets: { "C-1": "変えた後" } }, selector: "a[title='変えた後']" },
  ])("post_body_when_reference_changed ($name)", ({ body, html, patch, selector }) => {
    // 準備
    drawBody(html);
    const { container, rerender } = render(<PostBody body={body} {...propsOf(RECORDS)} />);
    const before = container.querySelector("[data-part=body]")?.firstElementChild;
    expect(container.querySelector(selector)).toBeNull();
    // 実行
    rerender(<PostBody body={body} {...propsOf({ ...RECORDS, ...patch })} />);
    // 検証
    expect(container.querySelector(selector)).not.toBeNull();
    expect(destroyMarkdown.mock.calls).toEqual([[before]]);
  });
});
