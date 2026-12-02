// PoC #787: 録音中の出来事を localStorage へ同期で書き込み、次に開いたときに常駐サーバーへ送信する（方式 1）。pagehide では sendBeacon でも送信する（方式 2）
import { workspacePath } from "@/shared/core/workspace-path";

/** 記録を溜める localStorage のキー */
export const POC_LOG_KEY = "mindstella-poc-reload-log";
/** 溜める件数の上限（超えたら先頭から捨てる） */
const POC_LOG_LIMIT = 2000;
/** 開いた 1 回を見分ける ID */
export const POC_PAGE_ID = `P-${String(Date.now())}-${Math.random().toString(36).slice(2, 6)}`;

export type PocEntry = { at: string; page: string; seq: number; type: string; visibility: string; detail: Record<string, unknown> };

let seq = 0;

const readAll = (): PocEntry[] => {
  try {
    const raw = localStorage.getItem(POC_LOG_KEY);
    return raw === null ? [] : (JSON.parse(raw) as PocEntry[]);
  } catch {
    return [];
  }
};

/** 出来事を 1 件、localStorage へ同期で書き込む（失敗しても投げない） */
export const pocLog = (type: string, detail: Record<string, unknown> = {}): void => {
  const entry: PocEntry = { at: new Date().toISOString(), page: POC_PAGE_ID, seq, type, visibility: document.visibilityState, detail };
  seq += 1;
  try {
    const all = readAll();
    all.push(entry);
    localStorage.setItem(POC_LOG_KEY, JSON.stringify(all.slice(-POC_LOG_LIMIT)));
  } catch (error) {
    console.warn("poc-reload-log", error);
  }
};

const endpoint = (via: string): string => `${workspacePath()}/api/poc/reload-log?via=${via}`;

/** 溜めた記録を fetch で送信し、送信できた分を localStorage から削除する */
export const pocFlush = async (): Promise<void> => {
  const sending = readAll();
  if (sending.length === 0) return;
  try {
    const response = await fetch(endpoint("fetch"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(sending) });
    if (!response.ok) {
      pocLog("flush-failed", { status: response.status });
      return;
    }
    // 送信している間に増えた分は残す
    const sent = new Set(sending.map((entry) => `${entry.page}:${String(entry.seq)}`));
    localStorage.setItem(POC_LOG_KEY, JSON.stringify(readAll().filter((entry) => !sent.has(`${entry.page}:${String(entry.seq)}`))));
  } catch (error) {
    pocLog("flush-failed", { error: String(error) });
  }
};

/** pagehide で、この回の記録の末尾を sendBeacon で送信する（方式 2。成否を記録する） */
const beacon = (persisted: boolean): void => {
  const mine = readAll().filter((entry) => entry.page === POC_PAGE_ID).slice(-50);
  const body = new Blob([JSON.stringify(mine)], { type: "text/plain" });
  const queued = navigator.sendBeacon(endpoint("beacon"), body);
  pocLog("beacon-queued", { queued, persisted, count: mine.length });
};

/** ページの出来事の記録を始め、開いたときの記録を書き込んでから溜めた分を送信する */
export const installPocReloadLog = (): void => {
  const navigation = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
  const previous = readAll().at(-1) ?? null;
  pocLog("page-load", { navigation: navigation?.type ?? null, url: location.pathname + location.search, previousLast: previous === null ? null : { page: previous.page, type: previous.type, at: previous.at } });
  addEventListener("pagehide", (event) => {
    pocLog("pagehide", { persisted: event.persisted });
    beacon(event.persisted);
  });
  addEventListener("pageshow", (event) => {
    pocLog("pageshow", { persisted: event.persisted });
    if (event.persisted) void pocFlush();
  });
  document.addEventListener("visibilitychange", () => {
    pocLog("visibilitychange", {});
    if (document.visibilityState === "visible") void pocFlush();
  });
  addEventListener("online", () => {
    pocLog("online", {});
  });
  addEventListener("offline", () => {
    pocLog("offline", {});
  });
  void pocFlush();
};
