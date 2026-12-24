import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  flushReloadLog,
  installReloadLog,
  logReload,
  RELOAD_LOG_BUFFER_LIMIT,
  RELOAD_LOG_KEY,
  RELOAD_LOG_SEND_LIMIT,
  type ReloadLogContext,
  type ReloadLogEntry,
} from "@/shared/adapters/reload-log";
import { workspaceKey } from "@/shared/core/workspace-path";
import { server } from "@/testing/msw/server";
import { WAIT_TIMEOUT_MS } from "@/testing/wait-timeout";

/** 配っているワークスペースのパス */
const WORKSPACE_PATH = "/w/mindstella-x-1";

/** 記録の送信先 */
const RELOAD_LOG_URL = `${WORKSPACE_PATH}/api/reload-log`;

/** 前の回の開いた ID */
const PREVIOUS_PAGE_ID = "3f2a9c1e-8b7d-4c2a-9e1f-0a1b2c3d4e5f";

/** 音声入力の間でない状態 */
const IDLE: ReloadLogContext = { phase: null, recordingId: null };

/** 録音中の状態 */
const RECORDING: ReloadLogContext = { phase: "recording", recordingId: "R-1" };

/** 前の回 PREVIOUS_PAGE_ID の連番 seq の記録（detail で値を重ねる） */
const previousEntry = ({ seq, detail = {} }: { seq: number; detail?: Record<string, unknown> }): ReloadLogEntry => ({
  page_id: PREVIOUS_PAGE_ID,
  seq,
  at: `2026-12-03T05:50:0${String(seq % 10)}.000Z`,
  event: "visibility_change",
  phase: "recording",
  recording_id: "R-0",
  detail,
});

/** 溜めた記録を取得する */
const readBuffer = (): ReloadLogEntry[] => JSON.parse(localStorage.getItem(workspaceKey({ key: RELOAD_LOG_KEY })) ?? "[]") as ReloadLogEntry[];

/** 溜めた記録を書き込む */
const writeBuffer = (entries: readonly ReloadLogEntry[]): void => {
  localStorage.setItem(workspaceKey({ key: RELOAD_LOG_KEY }), JSON.stringify(entries));
};

/** 送信先の応答を status にし、受けた本文を記録する（"network" は送信の失敗） */
const stubReloadLog = (status: number | "network") => {
  const bodies: { entries: ReloadLogEntry[] }[] = [];
  const sizes: number[] = [];
  const handler = { status };
  server.use(
    http.post(RELOAD_LOG_URL, async ({ request }) => {
      const text = await request.text();
      sizes.push(new TextEncoder().encode(text).length);
      bodies.push(JSON.parse(text) as { entries: ReloadLogEntry[] });
      if (handler.status === "network") return HttpResponse.error();
      return HttpResponse.json({ appended: 0, duplicates: 0, truncated: 0, rejected: 0 }, { status: handler.status });
    }),
  );
  return { bodies, sizes, handler };
};

/** 応答を待たせる送信先。1 回目は release で返却し、2 回目以降は 500 */
const stubGatedReloadLog = () => {
  const gate: { release: ((status: number) => void) | null } = { release: null };
  let calls = 0;
  server.use(
    http.post(RELOAD_LOG_URL, async () => {
      calls += 1;
      if (calls > 1) return HttpResponse.json({}, { status: 500 });
      const status = await new Promise<number>((resolve) => (gate.release = resolve));
      return HttpResponse.json({ appended: 1, duplicates: 0, truncated: 0, rejected: 0 }, { status });
    }),
  );
  return { gate, calls: () => calls };
};

/** sendBeacon を偽物にし、呼ばれた引数を記録する */
const stubBeacon = () => {
  // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で呼ぶ
  const sendBeacon = vi.fn<(url: string, data: Blob) => boolean>(() => true);
  vi.stubGlobal("navigator", Object.assign(Object.create(navigator) as Navigator, { sendBeacon }));
  return sendBeacon;
};

/** ページの出来事を persisted つきで発火させる */
const dispatchPageTransition = ({ type, persisted }: { type: "pagehide" | "pageshow"; persisted: boolean }): void => {
  const event = new Event(type);
  Object.defineProperty(event, "persisted", { value: persisted });
  window.dispatchEvent(event);
};

describe("reload-log", () => {
  const uninstalls: (() => void)[] = [];

  /** 記録を始め、テストの後に終える */
  const install = (context: ReloadLogContext): (() => void) => {
    const uninstall = installReloadLog(() => context);
    uninstalls.push(uninstall);
    return uninstall;
  };

  beforeEach(() => {
    history.replaceState(null, "", `${WORKSPACE_PATH}/`);
  });

  afterEach(() => {
    for (const uninstall of uninstalls.splice(0)) uninstall();
    history.replaceState(null, "", "/");
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  describe("installReloadLog", () => {
    // 開いたことを前の回の最後の記録と一緒に記録し、送信する（正常系）
    test("install_reload_log", async () => {
      // 準備
      writeBuffer([previousEntry({ seq: 1 }), previousEntry({ seq: 2 })]);
      vi.spyOn(performance, "getEntriesByType").mockReturnValue([{ type: "reload" } as unknown as PerformanceEntry]);
      const api = stubReloadLog(200);
      // 実行
      install(IDLE);
      await flushReloadLog();
      // 検証
      const sent = api.bodies.flatMap((body) => body.entries);
      const opened = sent.find((entry) => entry.event === "page_open");
      expect(opened).toMatchObject({
        seq: 1,
        phase: null,
        recording_id: null,
        detail: { navigation: "reload", previous_page_id: PREVIOUS_PAGE_ID, previous_event: "visibility_change", previous_at: "2026-12-03T05:50:02.000Z", buffered: 2 },
      });
      expect(readBuffer()).toEqual([]);
    });

    // ページを離れる時点で sendBeacon で送信する（正常系）
    test("install_reload_log_when_pagehide", async () => {
      // 準備
      stubReloadLog(500);
      const sendBeacon = stubBeacon();
      install(RECORDING);
      await flushReloadLog();
      // 実行
      dispatchPageTransition({ type: "pagehide", persisted: false });
      // 検証
      expect(sendBeacon).toHaveBeenCalledTimes(1);
      const [url, blob] = sendBeacon.mock.calls[0] ?? [];
      expect(url).toBe(RELOAD_LOG_URL);
      expect(blob?.type).toBe("text/plain");
      const body = JSON.parse((await blob?.text()) ?? "{}") as { entries: ReloadLogEntry[] };
      expect(body.entries.map((entry) => entry.event)).toEqual(["page_open", "pagehide"]);
      const buffered = readBuffer();
      expect(buffered).toHaveLength(3);
      expect(buffered[2]).toMatchObject({ event: "send_beacon", detail: { queued: true, count: 2 } });
    });

    // 音声入力の間でなければページの出来事を記録しない（正常系）
    test("install_reload_log_when_not_voice", async () => {
      // 準備
      stubReloadLog(500);
      install(IDLE);
      await flushReloadLog();
      vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      // 実行
      document.dispatchEvent(new Event("visibilitychange"));
      window.dispatchEvent(new Event("freeze"));
      // 検証
      expect(readBuffer().map((entry) => entry.event)).toEqual(["page_open"]);
    });

    // 表に戻ったら送信する（正常系）
    test("install_reload_log_when_visible", async () => {
      // 準備
      const api = stubReloadLog(500);
      install(IDLE);
      await flushReloadLog();
      api.handler.status = 200;
      vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      // 実行
      document.dispatchEvent(new Event("visibilitychange"));
      await flushReloadLog();
      // 検証
      expect(api.bodies).toHaveLength(2);
      expect(readBuffer()).toEqual([]);
    });

    // 返却した関数で受け取りを解除する（正常系）
    test("install_reload_log_when_uninstalled", async () => {
      // 準備
      stubReloadLog(500);
      const sendBeacon = stubBeacon();
      const uninstall = install(RECORDING);
      await flushReloadLog();
      const before = readBuffer().length;
      // 実行
      uninstall();
      dispatchPageTransition({ type: "pagehide", persisted: false });
      logReload({ event: "freeze" });
      // 検証
      expect(sendBeacon).not.toHaveBeenCalled();
      expect(readBuffer()).toHaveLength(before);
    });
  });

  describe("logReload", () => {
    // 連番と音声入力の状態を付けて溜める（正常系）
    test("log_reload", async () => {
      // 準備
      stubReloadLog(500);
      install({ phase: "paused", recordingId: "R" });
      await flushReloadLog();
      // 実行
      logReload({ event: "recording_pause", detail: { elapsed: 3 } });
      logReload({ event: "finish_start", detail: { from: "paused", mounted: true, restored: false } });
      // 検証
      const buffered = readBuffer();
      expect(buffered[1]).toMatchObject({ seq: 2, event: "recording_pause", phase: "paused", recording_id: "R", detail: { elapsed: 3 } });
      expect(buffered[2]).toMatchObject({ seq: 3, event: "finish_start", phase: "paused", recording_id: "R", detail: { from: "paused", mounted: true, restored: false } });
    });

    // 上限を超えたら先頭の記録から削除する（正常系）
    test("log_reload_when_full", async () => {
      // 準備（開いた記録を加えて上限ちょうどにする）
      writeBuffer(Array.from({ length: RELOAD_LOG_BUFFER_LIMIT - 1 }, (_, index) => previousEntry({ seq: index + 1 })));
      stubReloadLog(500);
      install(IDLE);
      await flushReloadLog();
      // 実行
      logReload({ event: "finish_end", detail: { kind: "inserted", mounted: true, alive: true } });
      // 検証
      const buffered = readBuffer();
      expect(buffered).toHaveLength(RELOAD_LOG_BUFFER_LIMIT);
      expect(buffered[0]).toMatchObject({ page_id: PREVIOUS_PAGE_ID, seq: 2 });
      expect(buffered.at(-1)).toMatchObject({ event: "finish_end" });
    });

    // 1 件の上限を超えたら detail を置き換える（正常系）
    test("log_reload_when_entry_too_large", async () => {
      // 準備
      stubReloadLog(500);
      install(IDLE);
      await flushReloadLog();
      // 実行
      logReload({ event: "finish_end", detail: { kind: "x".repeat(2000) } });
      // 検証
      expect(readBuffer().at(-1)?.detail).toEqual({ truncated: true });
    });

    // localStorage に書き込めなくても送出しない（異常系）
    test("log_reload_when_storage_fails", async () => {
      // 準備
      stubReloadLog(500);
      install(IDLE);
      await flushReloadLog();
      vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
        throw new DOMException("容量を超えた", "QuotaExceededError");
      });
      const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
      // 実行・検証
      expect(() => { logReload({ event: "freeze" }); }).not.toThrow();
      expect(warn).toHaveBeenCalledTimes(1);
    });

    // 始める前は記録しない（正常系）
    test("log_reload_when_not_installed", () => {
      // 実行
      logReload({ event: "freeze" });
      // 検証
      expect(localStorage.getItem(workspaceKey({ key: RELOAD_LOG_KEY }))).toBeNull();
    });
  });

  describe("flushReloadLog", () => {
    // 上限に収まる分ずつ送信し、200 の分を削除する（正常系）
    test("flush_reload_log", async () => {
      // 準備（1 件が約 300 バイト）
      writeBuffer(Array.from({ length: 300 }, (_, index) => previousEntry({ seq: index + 1, detail: { pad: "p".repeat(150) } })));
      const api = stubReloadLog(200);
      // 実行
      await flushReloadLog();
      // 検証
      expect(api.bodies.length).toBeGreaterThanOrEqual(2);
      expect(Math.max(...api.sizes)).toBeLessThanOrEqual(RELOAD_LOG_SEND_LIMIT);
      expect(api.bodies.flatMap((body) => body.entries)).toHaveLength(300);
      expect(readBuffer()).toEqual([]);
    });

    // 結果の変わらない応答では削除し、それ以外は残す（正常系）
    test.each([
      [400, 0],
      [415, 0],
      [403, 3],
      [413, 3],
      [500, 3],
      ["network", 3],
    ] as const)("flush_reload_log_when_rejected (%s)", async (status, remaining) => {
      // 準備
      writeBuffer([previousEntry({ seq: 1 }), previousEntry({ seq: 2 }), previousEntry({ seq: 3 })]);
      stubReloadLog(status);
      // 実行
      await expect(flushReloadLog()).resolves.toBeUndefined();
      // 検証
      expect(readBuffer()).toHaveLength(remaining);
    });

    // 送信中に加わった記録は残す（正常系）
    test("flush_reload_log_when_logged_during_send", async () => {
      // 準備
      const api = stubGatedReloadLog();
      install(IDLE);
      await vi.waitFor(() => { expect(api.gate.release).not.toBeNull(); }, WAIT_TIMEOUT_MS);
      // 実行
      logReload({ event: "freeze" });
      api.gate.release?.(200);
      await flushReloadLog();
      // 検証
      expect(readBuffer().map((entry) => entry.event)).toEqual(["freeze"]);
    });

    // 送信中に呼んでも同じ記録を重ねて送信しない（正常系）
    test("flush_reload_log_when_called_twice", async () => {
      // 準備
      writeBuffer([previousEntry({ seq: 1 })]);
      const api = stubGatedReloadLog();
      // 実行
      const first = flushReloadLog();
      const second = flushReloadLog();
      await vi.waitFor(() => { expect(api.gate.release).not.toBeNull(); }, WAIT_TIMEOUT_MS);
      api.gate.release?.(200);
      await first;
      // 検証
      expect(second).toBe(first);
      expect(api.calls()).toBe(1);
    });
  });
});
