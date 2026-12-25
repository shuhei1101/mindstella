import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { MarkdownBody } from "@/shared/components/markdown-body";
import * as fakeLibraries from "@/testing/libraries";

const { useLibrary, useLibraryWait, renderMarkdown, destroyMarkdown } = vi.hoisted(() => ({ useLibrary: vi.fn(), useLibraryWait: vi.fn(), renderMarkdown: vi.fn(), destroyMarkdown: vi.fn() }));
vi.mock("@/shared/adapters/libraries", () => ({ useLibrary, useLibraryWait }));
vi.mock("@/shared/core/body-links", async (importOriginal) => ({ ...(await importOriginal<object>()), renderMarkdown, destroyMarkdown }));

describe("MarkdownBody", () => {
  beforeEach(() => {
    useLibrary.mockReset();
    useLibraryWait.mockReset().mockReturnValue(null);
    renderMarkdown.mockReset();
    destroyMarkdown.mockReset();
  });

  // mdmark で描いた本文を配置し、削除すると片付ける（正常系）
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
    const rendered = container.firstElementChild?.firstElementChild;
    unmount();
    // 検証
    expect(renderMarkdown).toHaveBeenCalledWith({ source: "# 見出し", table: true, sideToc: false });
    expect(destroyMarkdown.mock.calls).toEqual([[rendered]]);
  });

  // 本文が変わると入れ替え、前の本文を片付ける（正常系）
  test("markdown_body_when_source_changed", () => {
    // 準備
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(({ source }: { source: string }) => {
      const root = document.createElement("div");
      root.textContent = source;
      return root;
    });
    const { container, rerender } = render(<MarkdownBody source="前" />);
    const before = container.firstElementChild?.firstElementChild;
    // 実行
    rerender(<MarkdownBody source="後" />);
    // 検証
    expect([...(container.firstElementChild?.childNodes ?? [])].map((node) => node.textContent)).toEqual(["後"]);
    expect(destroyMarkdown.mock.calls).toEqual([[before]]);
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
    await waitFor(() => { expect(renderMarkdown).toHaveBeenCalledWith({ source: "# 見出し", table: true, sideToc: expected }); });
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

  // 録音中は動画・音声と表のセルの再生のボタンで再生させず、再生位置だけを動かせる（正常系）
  test("markdown_body_when_media_blocked", async () => {
    // 準備: 動画と表のセルの再生のボタン（押すと本文の中に再生のダイアログを追加する）を持つ本文
    const play = vi.fn();
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.innerHTML = '<video src="a.mp4" controls></video><table><tbody><tr><td><button class="mdmark-media-open" data-media-src="b.mp4">再生</button></td></tr></tbody></table>';
      const video = root.querySelector("video");
      if (video !== null) {
        video.play = () => (play(), Promise.resolve());
        // jsdom の動画は長さと再生位置を持たないため、10 秒の動画として値を持たせる
        let position = 0;
        Object.defineProperty(video, "duration", { configurable: true, value: 10 });
        Object.defineProperty(video, "currentTime", { configurable: true, get: () => position, set: (value: number) => { position = value; } });
      }
      root.querySelector("button")?.addEventListener("click", () => {
        const dialog = document.createElement("dialog");
        dialog.className = "mdmark-media-modal";
        dialog.innerHTML = '<video src="b.mp4" controls></video>';
        dialog.open = true;
        root.append(dialog);
      });
      return root;
    });
    const onBlockedPlay = vi.fn();
    const user = userEvent.setup();
    const { container, rerender } = render(<MarkdownBody source="本文" mediaBlocked onBlockedPlay={onBlockedPlay} />);
    await waitFor(() => { expect(container.querySelector("video")).not.toBeNull(); });
    const video = container.querySelector<HTMLVideoElement>('video[src="a.mp4"]');
    if (video === null) throw new Error("動画がありません");
    // 実行: マーカー・動画・Space
    await user.click((await screen.findAllByRole("button", { name: "録音中のため再生できません" }))[0] as HTMLElement);
    await user.click(video);
    video.tabIndex = 0;
    video.focus();
    await user.keyboard(" ");
    // 検証
    expect(video.hasAttribute("controls")).toBe(false);
    expect(onBlockedPlay).toHaveBeenCalledTimes(3);
    expect(play).not.toHaveBeenCalled();
    // 実行: 表のセルの再生のボタン
    await user.click(screen.getByRole("button", { name: "再生" }));
    // 検証
    const dialog = container.querySelector("dialog.mdmark-media-modal");
    expect(dialog).not.toBeNull();
    await waitFor(() => expect(within(dialog as HTMLElement).getByRole("slider", { name: "再生位置" })).toBeInTheDocument());
    expect(dialog?.querySelector("video")?.hasAttribute("controls")).toBe(false);
    expect(within(dialog as HTMLElement).getByRole("button", { name: "録音中のため再生できません" })).toBeInTheDocument();
    // 実行: 再生位置のスライダーを 3 秒へ動かす
    const seek = screen.getAllByRole("slider", { name: "再生位置" })[0] as HTMLInputElement;
    fireEvent.input(seek, { target: { value: "3" } });
    // 検証
    expect(video.currentTime).toBe(3);
    expect(video.paused).toBe(true);
    // 実行: 録音を終えた
    rerender(<MarkdownBody source="本文" mediaBlocked={false} onBlockedPlay={onBlockedPlay} />);
    // 検証
    await waitFor(() => { expect(screen.queryByRole("button", { name: "録音中のため再生できません" })).toBeNull(); });
    expect(screen.queryByRole("slider", { name: "再生位置" })).toBeNull();
    expect(video.hasAttribute("controls")).toBe(true);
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
    await waitFor(() => { expect(renderMarkdown).toHaveBeenLastCalledWith({ source, table: true, sideToc: false, includes: { "../files/prompt.txt": "本文" } }); });
    expect(calls).toEqual(["files/prompt.txt"]);
    // 実行（includes を指定しない）
    renderMarkdown.mockClear();
    render(<MarkdownBody source={source} />);
    // 検証
    await waitFor(() => { expect(renderMarkdown).toHaveBeenCalled(); });
    expect(renderMarkdown.mock.calls.every(([input]) => !("includes" in (input as object)))).toBe(true);
    expect(calls).toEqual(["files/prompt.txt"]);
  });

  // 指定した場合のみ、mdmark を待つ間に読み込み中の表示を出す（正常系）
  test.each([
    { name: "specified", showLoading: { showLoading: true }, shown: true },
    { name: "omitted", showLoading: {}, shown: false },
  ])("markdown_body_when_library_loading ($name)", async ({ showLoading, shown }) => {
    // 準備
    useLibrary.mockImplementation(fakeLibraries.useLibrary);
    useLibraryWait.mockImplementation(fakeLibraries.useLibraryWait);
    renderMarkdown.mockImplementation(() => document.createElement("div"));
    fakeLibraries.holdLibraries(["mdmark"]);
    // 実行
    render(<MarkdownBody source="# 見出し" {...showLoading} />);
    // 検証
    expect(screen.queryByRole("status") !== null).toBe(shown);
    expect(renderMarkdown).not.toHaveBeenCalled();
    expect(screen.queryByText("# 見出し")).toBeNull();
    // 実行
    act(() => { fakeLibraries.releaseLibraries(); });
    // 検証
    await waitFor(() => { expect(renderMarkdown).toHaveBeenCalledTimes(1); });
    expect(screen.queryByRole("status")).toBeNull();
  });

  // 状態のキーを指定した本文のみ、変えた開閉を再マウントの後に復元する（正常系）
  test.each([
    { name: "specified", stateKey: { stateKey: "A-1" }, options: { stateKey: "A-1" }, expected: "true" },
    { name: "omitted", stateKey: {}, options: {}, expected: "false" },
  ])("markdown_body_when_state_key ($name)", async ({ stateKey, options, expected }) => {
    // 準備
    sessionStorage.clear();
    useLibrary.mockReturnValue({ status: "ready", library: {} });
    renderMarkdown.mockImplementation(() => {
      const root = document.createElement("div");
      root.innerHTML = '<h2 data-section-open="false">記録</h2><p>記録の段落</p>';
      return root;
    });
    const user = userEvent.setup();
    const first = render(<MarkdownBody source="## 記録" {...stateKey} />);
    await user.click(await screen.findByRole("button", { name: "記録を開閉" }));
    first.unmount();
    // 実行
    render(<MarkdownBody source="## 記録" {...stateKey} />);
    // 検証
    expect(await screen.findByRole("button", { name: "記録を開閉" })).toHaveAttribute("aria-expanded", expected);
    expect(renderMarkdown).toHaveBeenLastCalledWith({ source: "## 記録", table: true, sideToc: false, ...options });
  });
});
