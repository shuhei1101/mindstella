import { render, waitFor } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { PostBody } from "@/shared/components/post-body";
import classes from "@/shared/components/post-body.module.css";

const { useLibrary, renderMarkdown } = vi.hoisted(() => ({ useLibrary: vi.fn(), renderMarkdown: vi.fn() }));
vi.mock("@/shared/adapters/libraries", () => ({ useLibrary }));
vi.mock("@/shared/core/body-links", async (importOriginal) => ({ ...(await importOriginal<object>()), renderMarkdown, renderDiagrams: vi.fn() }));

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
});
