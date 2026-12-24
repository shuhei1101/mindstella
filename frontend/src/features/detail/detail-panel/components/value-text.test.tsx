import { act, render, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ValueText } from "@/features/detail/detail-panel/components/value-text";
import { SEARCH_SELECTION_ACTION } from "@/shared/adapters/mdmark-elements";
import type { MarkdownBodyProps } from "@/shared/components/markdown-body";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { finishVoice, pauseVoice, readVoiceState, resetVoiceStore, startVoice } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter } from "@/testing/render";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

// 録音を端末に残すモジュール（残せない状態にする）
vi.mock("@/shared/adapters/voice-persist", () => ({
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
