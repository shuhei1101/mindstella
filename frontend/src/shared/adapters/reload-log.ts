// 録音中・文字起こし中と開いたときの出来事を、読み込み直しの記録として localStorage に同期で溜め、常駐サーバーへ送信する

import { workspaceKey, workspacePath } from "@/shared/core/workspace-path";

/** 記録を溜める localStorage のキー（`workspaceKey` でワークスペースごとにする） */
export const RELOAD_LOG_KEY = "mindstella-reload-log";

/** 記録の送信先のパス（ワークスペースのパスの頭より後ろ） */
export const RELOAD_LOG_URL = "/api/reload-log";

/** 溜める記録の件数の上限 */
export const RELOAD_LOG_BUFFER_LIMIT = 500;

/** 1 回の送信の大きさの上限（本文の UTF-8 のバイト数） */
export const RELOAD_LOG_SEND_LIMIT = 52428;

/** 記録 1 件の大きさの上限（`JSON.stringify` の UTF-8 のバイト数） */
export const RELOAD_LOG_ENTRY_LIMIT = 1024;

/** 削除してよい応答の status（受け取った・再送信しても結果が変わらない） */
const SETTLED_STATUSES: ReadonlySet<number> = new Set([200, 400, 415]);

/** 記録する出来事 */
export type ReloadLogEvent =
  | "page_open"
  | "pagehide"
  | "pageshow"
  | "visibility_change"
  | "freeze"
  | "resume"
  | "events_open"
  | "events_error"
  | "events_reopen"
  | "recording_start"
  | "persist_stop"
  | "recording_pause"
  | "recording_resume"
  | "recording_stall"
  | "recording_cancel"
  | "restore_check"
  | "restore_open"
  | "finish_start"
  | "finish_end"
  | "voice_discard"
  | "orphan_transcribe_end"
  | "send_beacon";

/** 記録に付ける録音の段階 */
type ReloadLogPhase = "recording" | "paused" | "transcribing" | null;

/** localStorage に溜め、そのまま送信する記録 1 件 */
export type ReloadLogEntry = {
  /** 開いた回の ID */
  page_id: string;
  /** 開いた回の中の 1 からの連番 */
  seq: number;
  /** 記録した日時 */
  at: string;
  /** 出来事 */
  event: ReloadLogEvent;
  /** 記録した時点の録音の段階 */
  phase: ReloadLogPhase;
  /** 記録した時点の録音の ID */
  recording_id: string | null;
  /** 出来事ごとの値 */
  detail: Record<string, unknown>;
};

/** 記録に付ける音声入力の状態 */
export type ReloadLogContext = {
  /** 録音の段階。音声入力の間でなければ null */
  phase: ReloadLogPhase;
  /** 録音の ID。無ければ null */
  recordingId: string | null;
};

/** 記録した時点の音声入力の状態を返却する関数 */
type ReloadLogContextSource = () => ReloadLogContext;

/** `logReload` の指定 */
type LogReloadOptions = {
  /** 真なら、音声入力の間でなければ記録しない */
  onlyDuringVoice?: boolean;
};

/** 記録している回（`installReloadLog` から解除までの間だけ持つ） */
type ReloadLogSession = {
  pageId: string;
  seq: number;
  context: ReloadLogContextSource;
};

const encoder = new TextEncoder();

let session: ReloadLogSession | null = null;

let sending: Promise<void> | null = null;

/** UTF-8 のバイト数 */
const byteLength = (text: string): number => encoder.encode(text).length;

/** 溜めた記録を取得する。記録の配列の JSON でなければ空の配列 */
const readBuffer = (): ReloadLogEntry[] => {
  const text = localStorage.getItem(workspaceKey({ key: RELOAD_LOG_KEY }));
  if (text === null) return [];
  try {
    const parsed: unknown = JSON.parse(text);
    return Array.isArray(parsed) ? (parsed as ReloadLogEntry[]) : [];
  } catch {
    // 壊れた値: 空の配列から始める
    return [];
  }
};

/** 溜めた記録を末尾の上限件数にして書き込む */
const writeBuffer = (entries: readonly ReloadLogEntry[]): void => {
  localStorage.setItem(workspaceKey({ key: RELOAD_LOG_KEY }), JSON.stringify(entries.slice(-RELOAD_LOG_BUFFER_LIMIT)));
};

/** 先頭から、送信の本文が上限に収まる件数を取る（1 件は必ず取る） */
const takeSendable = (entries: readonly ReloadLogEntry[]): ReloadLogEntry[] => {
  const taken: ReloadLogEntry[] = [];
  let size = byteLength('{"entries":[]}');
  for (const entry of entries) {
    const added = byteLength(JSON.stringify(entry)) + (taken.length > 0 ? 1 : 0);
    if (taken.length > 0 && size + added > RELOAD_LOG_SEND_LIMIT) break;
    taken.push(entry);
    size += added;
  }
  return taken;
};

/** 送信の本文 */
const sendBody = (entries: readonly ReloadLogEntry[]): string => JSON.stringify({ entries });

/** 記録の組の文字列 */
const entryKey = (entry: Pick<ReloadLogEntry, "page_id" | "seq">): string => `${entry.page_id}#${String(entry.seq)}`;

/** ナビゲーションの種類。取れなければ null */
const navigationType = (): string | null => {
  if (typeof performance.getEntriesByType !== "function") return null;
  const [entry] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
  return entry?.type ?? null;
};

/** 出来事を記録する。`installReloadLog` の前と解除した後は何もしない */
export const logReload = ({ event, detail = {}, onlyDuringVoice }: { event: ReloadLogEvent; detail?: Record<string, unknown> } & LogReloadOptions): void => {
  if (session === null) return;
  const context = session.context();
  if (onlyDuringVoice === true && context.phase === null) return;
  session.seq += 1;
  const entry: ReloadLogEntry = {
    page_id: session.pageId,
    seq: session.seq,
    at: new Date().toISOString(),
    event,
    phase: context.phase,
    recording_id: context.recordingId,
    detail,
  };
  const recorded = byteLength(JSON.stringify(entry)) > RELOAD_LOG_ENTRY_LIMIT ? { ...entry, detail: { truncated: true } } : entry;
  try {
    writeBuffer([...readBuffer(), recorded]);
  } catch (error) {
    // 使用できない・容量を超えた: 音声入力を止めない
    console.warn("reload-log", error);
  }
};

/** 溜めた記録を上限に収まる分ずつ送信し、受け取られた分を削除する。送信中なら送信中の Promise を返却する */
export const flushReloadLog = (): Promise<void> => {
  if (sending !== null) return sending;
  const run = async (): Promise<void> => {
    for (;;) {
      const sendable = takeSendable(readBuffer());
      if (sendable.length === 0) return;
      let response: Response;
      try {
        response = await fetch(workspacePath() + RELOAD_LOG_URL, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: sendBody(sendable),
          keepalive: true,
        });
      } catch {
        // 送信の失敗: 残して次の契機で再送信する
        return;
      }
      if (!SETTLED_STATUSES.has(response.status)) return;
      const sent = new Set(sendable.map(entryKey));
      try {
        writeBuffer(readBuffer().filter((entry) => !sent.has(entryKey(entry))));
      } catch (error) {
        // 書き込めない: 次の契機で再送信する（常駐サーバーが重複を除く）
        console.warn("reload-log", error);
        return;
      }
    }
  };
  const current = run().finally(() => {
    sending = null;
  });
  sending = current;
  return current;
};

/** ページを離れる時点で、溜めた記録の先頭を sendBeacon で送信する */
const beaconReloadLog = (): void => {
  if (typeof navigator.sendBeacon !== "function") return;
  const sendable = takeSendable(readBuffer());
  if (sendable.length === 0) return;
  const queued = navigator.sendBeacon(workspacePath() + RELOAD_LOG_URL, new Blob([sendBody(sendable)], { type: "text/plain" }));
  logReload({ event: "send_beacon", detail: { queued, count: sendable.length } });
};

/** 読み込み直しの記録を始め、受け取りを解除する関数を返却する */
export const installReloadLog = (context: ReloadLogContextSource): (() => void) => {
  const buffered = readBuffer();
  const pageId = crypto.randomUUID();
  const previous = buffered.at(-1);
  session = { pageId, seq: 0, context };
  logReload({ event: "page_open", detail: {
    navigation: navigationType(),
    previous_page_id: previous?.page_id ?? null,
    previous_event: previous?.event ?? null,
    previous_at: previous?.at ?? null,
    buffered: buffered.length,
  } });
  const onPageHide = (event: PageTransitionEvent): void => {
    logReload({ event: "pagehide", detail: { persisted: event.persisted }, onlyDuringVoice: true });
    beaconReloadLog();
  };
  const onPageShow = (event: PageTransitionEvent): void => {
    logReload({ event: "pageshow", detail: { persisted: event.persisted }, onlyDuringVoice: true });
  };
  const onFreeze = (): void => {
    logReload({ event: "freeze", onlyDuringVoice: true });
  };
  const onResume = (): void => {
    logReload({ event: "resume", onlyDuringVoice: true });
  };
  const onVisibilityChange = (): void => {
    logReload({ event: "visibility_change", detail: { state: document.visibilityState }, onlyDuringVoice: true });
    if (document.visibilityState === "visible") void flushReloadLog();
  };
  window.addEventListener("pagehide", onPageHide);
  window.addEventListener("pageshow", onPageShow);
  window.addEventListener("freeze", onFreeze);
  window.addEventListener("resume", onResume);
  document.addEventListener("visibilitychange", onVisibilityChange);
  void flushReloadLog();
  return () => {
    window.removeEventListener("pagehide", onPageHide);
    window.removeEventListener("pageshow", onPageShow);
    window.removeEventListener("freeze", onFreeze);
    window.removeEventListener("resume", onResume);
    document.removeEventListener("visibilitychange", onVisibilityChange);
    if (session?.pageId === pageId) session = null;
  };
};
