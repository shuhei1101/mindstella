// PoC: 録音の断片と、ページの出来事を IndexedDB に保存する
const DB_NAME = "mindstella-poc-voice";
const DB_VERSION = 1;

/** 保存した録音の断片 */
export type PocChunk = { recording: string; seq: number; at: number; phase: string; blob: Blob };

/** 記録した出来事 */
export type PocEvent = { at: number; type: string; detail: string };

/** 録音を始めたときの情報 */
export type PocRecording = { recording: string; mimeType: string; startedAt: number; state: string };

let opening: Promise<IDBDatabase> | null = null;

const openDb = (): Promise<IDBDatabase> => {
  if (opening !== null) return opening;
  opening = new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      db.createObjectStore("chunks", { keyPath: ["recording", "seq"] });
      db.createObjectStore("events", { autoIncrement: true });
      db.createObjectStore("recordings", { keyPath: "recording" });
    };
    request.onsuccess = () => {
      resolve(request.result);
    };
    request.onerror = () => {
      reject(request.error ?? new Error("indexedDB.open"));
    };
  });
  return opening;
};

const run = async (store: string, mode: IDBTransactionMode, action: (target: IDBObjectStore) => IDBRequest | undefined): Promise<unknown> => {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction(store, mode);
    const request = action(transaction.objectStore(store));
    transaction.oncomplete = () => {
      resolve(request?.result);
    };
    transaction.onerror = () => {
      reject(transaction.error ?? new Error("transaction"));
    };
  });
};

/** 出来事を 1 件記録する。記録に失敗したらコンソールに出す */
export const pocLog = (type: string, detail = ""): void => {
  run("events", "readwrite", (store) => store.add({ at: Date.now(), type, detail } satisfies PocEvent)).catch((error: unknown) => {
    console.error("poc-log", error);
  });
};

/** 録音を始めたときの情報を保存する */
export const pocStartRecording = ({ recording, mimeType }: { recording: string; mimeType: string }): void => {
  run("recordings", "readwrite", (store) => store.put({ recording, mimeType, startedAt: Date.now(), state: "recording" } satisfies PocRecording)).catch((error: unknown) => {
    pocLog("recording-save-failed", String(error));
  });
  pocLog("recording-start", `${recording} ${mimeType}`);
};

/** 録音の状態を書き換える（recording・paused・finished・cancelled） */
export const pocRecordingState = ({ recording, state }: { recording: string; state: string }): void => {
  run("recordings", "readwrite", (store) => {
    const get = store.get(recording);
    get.onsuccess = () => {
      const found = get.result as PocRecording | undefined;
      if (found !== undefined) store.put({ ...found, state });
    };
    return undefined;
  }).catch((error: unknown) => {
    pocLog("recording-state-failed", String(error));
  });
  pocLog(`recording-${state}`, recording);
};

let failures = 0;

/** 断片を 1 件保存する */
export const pocSaveChunk = (chunk: PocChunk): void => {
  run("chunks", "readwrite", (store) => store.put(chunk)).catch((error: unknown) => {
    failures += 1;
    pocLog("chunk-save-failed", `${chunk.recording}#${String(chunk.seq)} ${String(error)}`);
  });
};

/** このページを開いてからの断片の保存の失敗の件数 */
export const pocFailures = (): number => failures;

export const pocListEvents = async (): Promise<PocEvent[]> => (await run("events", "readonly", (store) => store.getAll())) as PocEvent[];

export const pocListRecordings = async (): Promise<PocRecording[]> => (await run("recordings", "readonly", (store) => store.getAll())) as PocRecording[];

export const pocListChunks = async (): Promise<PocChunk[]> => (await run("chunks", "readonly", (store) => store.getAll())) as PocChunk[];

/** 全ての保存を削除する */
export const pocClear = async (): Promise<void> => {
  for (const store of ["chunks", "events", "recordings"]) await run(store, "readwrite", (target) => target.clear());
};

/** ページの出来事の記録を始める（SPA の起点から 1 回呼ぶ） */
export const pocWatchPage = (): void => {
  const navigation = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
  const discarded = (document as { wasDiscarded?: boolean }).wasDiscarded;
  pocLog("page-load", `navigation=${navigation?.type ?? "?"} wasDiscarded=${String(discarded)} url=${location.pathname}${location.search}`);
  window.addEventListener("pagehide", (event) => {
    pocLog("pagehide", `persisted=${String(event.persisted)}`);
  });
  window.addEventListener("pageshow", (event) => {
    pocLog("pageshow", `persisted=${String(event.persisted)}`);
  });
  document.addEventListener("visibilitychange", () => {
    pocLog("visibilitychange", document.visibilityState);
  });
  document.addEventListener("freeze", () => {
    pocLog("freeze");
  });
  document.addEventListener("resume", () => {
    pocLog("resume");
  });
  window.addEventListener("beforeunload", () => {
    pocLog("beforeunload");
  });
};
