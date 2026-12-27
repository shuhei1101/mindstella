import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ValueText } from "@/features/detail/detail-panel/components/value-text";
import { SEARCH_SELECTION_ACTION } from "@/shared/adapters/mdmark-elements";
import type { MarkdownBodyProps } from "@/shared/components/markdown-body";
import { TERM_TIP_ID } from "@/shared/core/body-links";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { hideTermTip } from "@/shared/core/term-tips";
import { finishVoice, pauseVoice, readVoiceState, resetVoiceStore, startVoice } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { getLibrary } from "@/testing/libraries";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter } from "@/testing/render";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

// 録音を端末に残すモジュール（残せない状態にする）
vi.mock("@/shared/adapters/voice-persist", async (original) => ({
  ...(await original<object>()),
  beginPersist: () => Promise.resolve(null),
  listPersisted: () => Promise.resolve([]),
  loadPersistedAudio: () => Promise.resolve(new Blob()),
  removePersisted: () => Promise.resolve(),
}));

// Markdown の本文に渡る props を記録する
const bodies = vi.hoisted(() => ({ props: [] as MarkdownBodyProps[] }));
vi.mock("@/shared/components/markdown-body", () => ({
  MarkdownBody: (props: MarkdownBodyProps) => {
    bodies.props.push(props);
    return null;
  },
}));

afterEach(() => {
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
  bodies.props.length = 0;
});

const DATA = { decisions: [{ id: "D-1", title: "保存先", status: "未決定" }], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] }, settings: {}, bodies: {} } as unknown as MindmapData;

describe("ValueText", () => {
  // 値の中の項目の ID をリンクにする（正常系）
  test("value_text_when_item_id", async () => {
    // 準備
    const onOpen = vi.fn();
    // 実行
    const { container } = render(<ValueText value="D-1 と D-99 を比べる" index={buildIndex(DATA)} selfId="T-1" onOpen={onOpen} threads={null} />);
    // 検証
    const link = await waitFor(() => {
      const found = container.querySelector<HTMLElement>("[data-id='D-1']");
      if (found === null) throw new Error("D-1 のリンクがまだ無い");
      return found;
    });
    link.click();
    expect(onOpen).toHaveBeenCalledWith("D-1");
    expect(container.querySelector("[data-id='D-99']")).toBeNull();
    expect(container).toHaveTextContent("D-1 と D-99 を比べる");
  });

  /** mdmark の `mount` を見張り、片付けの回数を記録する */
  const spyMount = () => {
    const destroy = vi.fn();
    const mount = vi.spyOn(getLibrary("mdmark") as { mount: (options: { el: HTMLElement; markdown: string }) => unknown }, "mount").mockImplementation(({ el, markdown }) => {
      el.innerHTML = markdown;
      return { destroy };
    });
    return { mount, destroy };
  };
  const withDecisions = (decisions: { id: string; title: string }[]) => buildIndex({ ...DATA, decisions: decisions.map((item) => ({ ...item, status: "未決定" })) });

  // 値が参照しない記録と操作の関数の変更では描き直さない（正常系）
  test("value_text_when_unrelated_changed", () => {
    // 準備
    const { mount } = spyMount();
    const before = vi.fn();
    const after = vi.fn();
    const { container, rerender } = render(<ValueText value="D-1 を確認" index={withDecisions([{ id: "D-1", title: "保存先" }, { id: "D-9", title: "前" }])} selfId="T-1" onOpen={before} threads={() => null} />);
    const link = container.querySelector<HTMLElement>("[data-id='D-1']");
    // 実行
    rerender(<ValueText value="D-1 を確認" index={withDecisions([{ id: "D-1", title: "保存先" }, { id: "D-9", title: "後" }])} selfId="T-1" onOpen={after} threads={() => null} />);
    link?.click();
    // 検証
    expect(mount).toHaveBeenCalledTimes(1);
    expect(link).toBeInTheDocument();
    expect(before).not.toHaveBeenCalled();
    expect(after).toHaveBeenCalledWith("D-1");
    mount.mockRestore();
  });

  // 値が参照する項目を追加すると描き直し、前の値を片付ける（正常系）
  test("value_text_when_reference_added", () => {
    // 準備
    const { mount, destroy } = spyMount();
    const { container, rerender } = render(<ValueText value="D-2 を確認" index={withDecisions([])} selfId="T-1" onOpen={vi.fn()} threads={null} />);
    expect(container.querySelector("[data-id='D-2']")).toBeNull();
    // 実行
    rerender(<ValueText value="D-2 を確認" index={withDecisions([{ id: "D-2", title: "追加" }])} selfId="T-1" onOpen={vi.fn()} threads={null} />);
    // 検証
    expect(container.querySelector("[data-id='D-2']")).not.toBeNull();
    expect(destroy).toHaveBeenCalledTimes(1);
    mount.mockRestore();
  });

  // リンクとマーカーに乗せる・フォーカスすると、描いた後に変わった値をツールチップに出す（正常系）
  test.each([
    { name: "item_id", mark: "a.idref[data-id='D-1']", after: { decisions: [{ id: "D-1", title: "変えた後の題", status: "未決定" }] }, expected: "変えた後の題" },
    { name: "term", mark: "a.term[data-id='G-1']", after: { terms: [{ id: "G-1", title: "保存先", meaning: "変えた後の意味" }] }, expected: "変えた後の意味" },
  ])("value_text_when_tip_source_changed ($name)", async ({ mark, after, expected }) => {
    // 準備
    const { renderedMdmark } = await import("@/testing/mdmark-render");
    const library = getLibrary("mdmark") as Pick<typeof renderedMdmark, "mount"> & { collectMatches?: typeof renderedMdmark.collectMatches };
    library.collectMatches = renderedMdmark.collectMatches;
    const mount = vi.spyOn(library, "mount").mockImplementation(renderedMdmark.mount);
    const records = { ...DATA, terms: [{ id: "G-1", title: "保存先", meaning: "変える前の意味" }] };
    const value = (data: object) => <ValueText value="D-1 の保存先を確認" index={buildIndex({ ...records, ...data })} selfId="T-1" onOpen={vi.fn()} threads={null} />;
    const { container, rerender } = render(value({}));
    // 実行
    rerender(value(after));
    const element = container.querySelector(mark) ?? container;
    const tips = [fireEvent.mouseOver, fireEvent.focusIn].map((move) => {
      move(element);
      const tip = document.getElementById(TERM_TIP_ID)?.textContent;
      hideTermTip(true);
      return tip;
    });
    // 検証
    expect(tips).toEqual([expect.stringContaining(expected), expect.stringContaining(expected)]);
    expect(mount).toHaveBeenCalledTimes(1);
    mount.mockRestore();
    delete library.collectMatches;
  });
});

describe("ValueText の録音中の再生", () => {
  // 録音中・一時停止の間は本文の動画・音声を再生させない（正常系）
  test.each([
    ["recording", true],
    ["paused", true],
    ["transcribing", false],
    [null, false],
  ] as const)("value_text_when_recording (%s)", async (phase, blocked) => {
    // 準備
    const pending: { reply: ((response: Response) => void) | null } = { reply: null };
    let finishing: Promise<unknown> | null = null;
    if (phase !== null) {
      installFakeMedia();
      installFakeWakeLock();
      await startVoice({ key: "T-1#", destination: { target: "T-1", loc: null }, view: "panel", label: "T-1 へのコメント", body: "", selection: { start: 0, end: 0 } });
      if (phase === "paused") pauseVoice();
      if (phase === "transcribing") {
        server.use(http.post("/api/transcriptions", () => new Promise<Response>((resolve) => (pending.reply = resolve))));
        finishing = finishVoice({ body: "", start: 0, end: 0, finish: "insert", mounted: () => true, refreshComments: () => Promise.resolve() });
        await vi.waitFor(() => { expect(pending.reply).not.toBeNull(); }, WAIT_TIMEOUT_MS);
      }
    }
    // 実行
    render(<ValueText value={'<video src="a.mp4"></video>'} />);
    const props = bodies.props.at(-1);
    act(() => props?.onBlockedPlay?.());
    // 検証
    expect(props?.mediaBlocked ?? false).toBe(blocked);
    if (blocked) expect(readVoiceState().notice?.kind).toBe("playback-blocked");
    pending.reply?.(HttpResponse.json({ text: "x" }));
    await finishing;
  });
  // 値を、そのキーへのレビュー中のコメントだけを持つ `<mdmark-comments>` の中に描く（正常系）
  test("value_text_when_comments", async () => {
    // 準備
    const items = [
      { id: "C-1", target: "T-1", loc: { kind: "value", key: "reason", quote: "理由", prefix: "", suffix: "" }, body: "理由へ", thread: null, created: "2026-11-01T00:00:00+00:00" },
      { id: "C-2", target: "T-1", loc: { kind: "value", key: "lead", quote: "理由", prefix: "", suffix: "" }, body: "別のキーへ", thread: null, created: "2026-11-01T00:00:00+00:00" },
      { id: "C-3", target: "T-1", loc: { kind: "body", quote: "理由", prefix: "", suffix: "" }, body: "本文へ", thread: null, created: "2026-11-01T00:00:00+00:00" },
    ];
    server.use(http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })));
    // 実行
    const { container } = await renderInPreviewRouter({ path: "/", ui: <ValueText value="理由の文" commentKey="reason" index={buildIndex(DATA)} selfId="T-1" onOpen={vi.fn()} threads={null} comments /> });
    // 検証
    const scope = await waitFor(() => {
      const found = container.querySelector<HTMLElement & { comments: { id: string }[]; externalForm: boolean; selectionActions: unknown }>("mdmark-comments");
      if (found === null || found.comments.length === 0) throw new Error("コメントがまだ無い");
      return found;
    });
    expect(scope.comments).toEqual([expect.objectContaining({ id: "C-1", body: "理由へ" })]);
    expect(scope.externalForm).toBe(true);
    expect(scope.selectionActions).toEqual([SEARCH_SELECTION_ACTION]);
    await waitFor(() => expect(scope).toHaveTextContent("理由の文"));
  });
});
