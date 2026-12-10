import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

  // 録音中は動画・音声と表のセルの再生のボタンで再生させない（正常系）
  test("markdown_body_when_media_blocked", async () => {
    // 準備: 動画と表のセルの再生のボタン（押すと再生のダイアログを開く）を持つ本文
    const opened: string[] = [];
    const play = vi.fn();
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.innerHTML = '<video src="a.mp4" controls></video><table><tbody><tr><td><button class="mdmark-media-open" data-media-src="b.mp4">再生</button></td></tr></tbody></table>';
      const video = root.querySelector("video");
      if (video !== null) video.play = () => (play(), Promise.resolve());
      root.querySelector("button")?.addEventListener("click", () => opened.push("b.mp4"));
      return root;
    });
    const onBlockedPlay = vi.fn();
    const user = userEvent.setup();
    const { container, rerender } = render(<MarkdownBody source="本文" mediaBlocked onBlockedPlay={onBlockedPlay} />);
    await waitFor(() => expect(container.querySelector("video")).not.toBeNull());
    // 実行
    await user.click(await screen.findByRole("button", { name: "録音中のため再生できません" }));
    await user.click(screen.getByRole("button", { name: "再生" }));
    // 検証
    expect(container.querySelector("video")?.hasAttribute("controls")).toBe(false);
    expect(onBlockedPlay).toHaveBeenCalledTimes(2);
    expect(opened).toEqual([]);
    expect(container.querySelector("dialog")).toBeNull();
    expect(play).not.toHaveBeenCalled();
    // 実行: 録音を終えた
    rerender(<MarkdownBody source="本文" mediaBlocked={false} onBlockedPlay={onBlockedPlay} />);
    // 検証
    await waitFor(() => expect(screen.queryByRole("button", { name: "録音中のため再生できません" })).toBeNull());
    expect(container.querySelector("video")?.hasAttribute("controls")).toBe(true);
  });

  // 取り込み先の本文を取得して描き直す（正常系）
  test("markdown_body_when_includes", async () => {
    // 準備
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(() => document.createElement("div"));
    const source = '<!-- include: {"path": "../files/prompt.txt"} -->\n';
    const calls: string[] = [];
    const load = (path: string): Promise<string | null> => {
      calls.push(path);
      return Promise.resolve(path === "files/prompt.txt" ? "本文" : null);
    };
    // 実行
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MarkdownBody source={source} includes={{ docPath: "docs/A-1.mark.md", load }} />
      </QueryClientProvider>,
    );
    // 検証
    await waitFor(() => expect(renderMarkdown).toHaveBeenLastCalledWith(source, { table: true, sideToc: false, includes: { "../files/prompt.txt": "本文" } }));
    expect(calls).toEqual(["files/prompt.txt"]);
    // 実行（includes を指定しない）
    renderMarkdown.mockClear();
    render(<MarkdownBody source={source} />);
    // 検証
    await waitFor(() => expect(renderMarkdown).toHaveBeenCalled());
    expect(renderMarkdown.mock.calls.every(([, options]) => !("includes" in (options as object)))).toBe(true);
    expect(calls).toEqual(["files/prompt.txt"]);
  });
});
