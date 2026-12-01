import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { MarkdownBody } from "@/shared/components/markdown-body";

const { useLibrary, renderMarkdown } = vi.hoisted(() => ({ useLibrary: vi.fn(), renderMarkdown: vi.fn() }));
vi.mock("@/shared/adapters/libraries", () => ({ useLibrary }));
vi.mock("@/shared/core/body-links", async (importOriginal) => ({ ...(await importOriginal<object>()), renderMarkdown }));

describe("MarkdownBody", () => {
  beforeEach(() => {
    useLibrary.mockReset();
    renderMarkdown.mockReset();
  });

  // mdmark で描いた本文を配置し、除外すると片付ける（正常系）
  test("markdown_body", async () => {
    // 準備
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.innerHTML = "<h1>見出し</h1>";
      return root;
    });
    // 実行
    const { container, unmount } = render(<MarkdownBody source="# 見出し" />);
    await waitFor(() => expect(screen.getByRole("heading", { name: "見出し" })).toBeInTheDocument());
    const host = container.firstElementChild;
    unmount();
    // 検証
    expect(renderMarkdown).toHaveBeenCalledWith("# 見出し", { table: true, sideToc: false });
    expect(host?.childNodes).toHaveLength(0);
  });

  // sideToc を指定したときだけ右側の目次をオンにして描く（正常系）
  test.each([
    { name: "side_toc", sideToc: true, expected: true },
    { name: "no_side_toc", sideToc: undefined, expected: false },
  ])("markdown_body_when_side_toc ($name)", async ({ sideToc, expected }) => {
    // 準備
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(() => document.createElement("div"));
    // 実行
    render(<MarkdownBody source="# 見出し" {...(sideToc === undefined ? {} : { sideToc })} />);
    // 検証
    await waitFor(() => expect(renderMarkdown).toHaveBeenCalledWith("# 見出し", { table: true, sideToc: expected }));
  });

  // 読み込めない（異常系）
  test("markdown_body_when_library_failed", () => {
    // 準備
    useLibrary.mockReturnValue({ status: "failed", library: null });
    // 実行
    render(<MarkdownBody source="# 見出し" />);
    // 検証
    expect(screen.getByText("# 見出し")).toBeInTheDocument();
    expect(screen.getByText(/mdmark/)).toBeInTheDocument();
  });
});
