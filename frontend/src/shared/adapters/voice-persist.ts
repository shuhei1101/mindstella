// 録音の断片と録音を始めた入力欄をブラウザの IndexedDB に残し、読み込み直した後に戻す。録音中のタブは Web Locks API で録音の ID のロックを持つ
import { RULES } from "@/shared/core/edits";
import type { VoiceDestination, VoiceView } from "@/shared/stores/voice-store";

/** IndexedDB のデータベースの名前 */
export const VOICE_DB_NAME = "mindstella-voice";

/** Web Locks API のロックの名前の頭（`{VOICE_LOCK_PREFIX}{録音の ID}`） */
export const VOICE_LOCK_PREFIX = "mindstella-voice:";

/** 1 つの録音の断片の合計の上限（バイト） */
export const RECORDING_PERSIST_SIZE_LIMIT = 80_000_000;

/** 残す録音の保存形式のバージョン。向けた先の値の意味を変える場合に上げる */
export const RECORDING_FORMAT_VERSION = 2;

const RECORDINGS = "recordings";
const CHUNKS = "chunks";

/** 残した録音（`recordings` の 1 件） */
export type PersistedRecording = {
  id: string;
  workspace: string;
  key: string;
  destination: VoiceDestination;
  view: VoiceView;
  label: string;
  selection: { start: number; end: number };
  mimeType: string;
  phase: "recording" | "paused";
  elapsed: number;
  bytes: number;
  chunks: number;
  startedAt: number;
  /** 書き込んだときの `RECORDING_FORMAT_VERSION`。1 は持たない */
  version?: number;
};

/** 残した断片（`chunks` の 1 件） */
type PersistedChunk = { id: string; seq: number; data: ArrayBuffer };

/** 書き込みの結果 */
export type PersistResult = "saved" | "over-limit" | "failed";

/** 段階と経過の秒数 */
export type PersistProgress = Pick<PersistedRecording, "phase" | "elapsed">;

/** 録音中の 1 回分の書き込みのハンドル */
export type PersistHandle = {
  id: string;
  append: (input: { chunk: Blob; progress: PersistProgress }) => Promise<PersistResult>;
  update: (progress: PersistProgress) => Promise<PersistResult>;
  remove: () => Promise<void>;
};

/** beginPersist の meta */
type PersistMeta = Pick<PersistedRecording, "workspace" | "key" | "destination" | "view" | "label" | "selection" | "mimeType">;

type DatabaseOption = { database?: string };

/** IDBRequest の結果を待つ */
const requestDone = <T>(request: IDBRequest<T>): Promise<T> =>
  new Promise<T>((resolve, reject) => {
    request.onsuccess = () => { resolve(request.result); };
    request.onerror = () => { reject(request.error ?? new Error("IndexedDB の要求に失敗しました")); };
  });

/** トランザクションの完了を待つ */
const transactionDone = (transaction: IDBTransaction): Promise<void> =>
  new Promise<void>((resolve, reject) => {
    transaction.oncomplete = () => { resolve(); };
    transaction.onerror = () => { reject(transaction.error ?? new Error("IndexedDB のトランザクションに失敗しました")); };
    transaction.onabort = () => { reject(transaction.error ?? new Error("IndexedDB のトランザクションが中断されました")); };
  });

/** データベースを開く（無ければ 2 つのオブジェクトストアを作る） */
const openDatabase = (database: string): Promise<IDBDatabase> => {
  const request = indexedDB.open(database, 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore(RECORDINGS, { keyPath: "id" });
    request.result.createObjectStore(CHUNKS, { keyPath: ["id", "seq"] });
  };
  return requestDone(request);
};

/** データベースを開いて処理し、閉じる */
const withDatabase = async <T>({ database, run }: { database: string; run: (db: IDBDatabase) => Promise<T> }): Promise<T> => {
  const db = await openDatabase(database);
  try {
    return await run(db);
  } finally {
    db.close();
  }
};

/** その録音の断片の範囲 */
const chunkRange = (id: string): IDBKeyRange => IDBKeyRange.bound([id, 0], [id, Number.POSITIVE_INFINITY]);

/** recordings の 1 件と chunks の `[id, *]` を 1 つのトランザクションで削除する */
const deleteRecording = async ({ db, id }: { db: IDBDatabase; id: string }): Promise<void> => {
  const transaction = db.transaction([RECORDINGS, CHUNKS], "readwrite");
  transaction.objectStore(RECORDINGS).delete(id);
  transaction.objectStore(CHUNKS).delete(chunkRange(id));
  await transactionDone(transaction);
};

/** 持っているロック。`release` で解き、`released` で解き終えるのを待つ */
type HeldLock = { release: () => void; released: Promise<unknown> };

/** Web Locks API のロックを取る。ifAvailable で取れなければ null */
const acquireLock = ({ id, ifAvailable }: { id: string; ifAvailable: boolean }): Promise<HeldLock | null> =>
  new Promise((resolve, reject) => {
    let release: () => void = () => {};
    const held = new Promise<void>((done) => {
      release = done;
    });
    const released = navigator.locks.request(`${VOICE_LOCK_PREFIX}${id}`, { ifAvailable }, (lock) => {
      if (lock === null) {
        resolve(null);
        return undefined;
      }
      resolve({ release, released });
      return held;
    });
    released.catch(reject);
  });

/** Web Locks API を持つか */
const locksSupported = (): boolean => typeof (navigator as { locks?: unknown }).locks === "object";

/** 録音の ID を振ってロックを持ち、入力欄を書き込んで、書き込みのハンドルを返却する。残せないときは null */
export const beginPersist = async ({ meta, database = VOICE_DB_NAME, limit = RECORDING_PERSIST_SIZE_LIMIT }: { meta: PersistMeta; limit?: number } & DatabaseOption): Promise<PersistHandle | null> => {
  if (!locksSupported()) return null;
  const id = crypto.randomUUID();
  const lock = await acquireLock({ id, ifAvailable: false });
  if (lock === null) return null;
  let recording: PersistedRecording = { ...meta, id, phase: "recording", elapsed: 0, bytes: 0, chunks: 0, startedAt: Date.now(), version: RECORDING_FORMAT_VERSION };
  let db: IDBDatabase;
  try {
    db = await openDatabase(database);
    await requestDone(db.transaction(RECORDINGS, "readwrite").objectStore(RECORDINGS).put(recording));
  } catch {
    // 開けない・書き込めない（プライベートブラウズ・容量の超過）: 端末に残さずに録音を続ける
    lock.release();
    await lock.released;
    return null;
  }
  /** 受け取った順に 1 つずつ書き込む */
  let queue: Promise<unknown> = Promise.resolve();
  /** 以降を残さない結果（上限を超えた・書き込めなかった） */
  let stopped: PersistResult | null = null;
  const enqueue = (write: () => Promise<PersistResult>): Promise<PersistResult> => {
    const next = queue.then(async (): Promise<PersistResult> => {
      if (stopped !== null) return stopped;
      try {
        return await write();
      } catch {
        // 書き込めない: 以降の断片も残さない
        stopped = "failed";
        return stopped;
      }
    });
    queue = next;
    return next;
  };
  const append = ({ chunk, progress }: { chunk: Blob; progress: PersistProgress }): Promise<PersistResult> =>
    enqueue(async () => {
      if (recording.bytes + chunk.size > limit) {
        stopped = "over-limit";
        return stopped;
      }
      const next = { ...recording, ...progress, bytes: recording.bytes + chunk.size, chunks: recording.chunks + 1 };
      const data = await chunk.arrayBuffer();
      const transaction = db.transaction([RECORDINGS, CHUNKS], "readwrite");
      transaction.objectStore(CHUNKS).put({ id, seq: recording.chunks, data } satisfies PersistedChunk);
      transaction.objectStore(RECORDINGS).put(next);
      await transactionDone(transaction);
      recording = next;
      return "saved";
    });
  const update = (progress: PersistProgress): Promise<PersistResult> =>
    enqueue(async () => {
      const next = { ...recording, ...progress };
      await requestDone(db.transaction(RECORDINGS, "readwrite").objectStore(RECORDINGS).put(next));
      recording = next;
      return "saved";
    });
  const remove = async (): Promise<void> => {
    await queue;
    try {
      await deleteRecording({ db, id });
    } finally {
      db.close();
      lock.release();
      await lock.released;
    }
  };
  return { id, append, update, remove };
};

/** 残した録音を削除する。開けないときは何もしない */
export const removePersisted = async ({ id, database = VOICE_DB_NAME }: { id: string } & DatabaseOption): Promise<void> => {
  try {
    await withDatabase({ database, run: (db) => deleteRecording({ db, id }) });
  } catch {
    // 開けない: 削除するものは無い
  }
};

/** 開いたワークスペースの録音のうち、ロックを取れたものを始めた順に返却する。断片が 0 個のものは削除して返却しない */
export const listPersisted = async ({ workspace, database = VOICE_DB_NAME }: { workspace: string } & DatabaseOption): Promise<{ recording: PersistedRecording; release: () => void }[]> => {
  if (!locksSupported()) return [];
  let recordings: PersistedRecording[];
  try {
    recordings = await withDatabase({ database, run: (db) => requestDone(db.transaction(RECORDINGS).objectStore(RECORDINGS).getAll() as IDBRequest<PersistedRecording[]>) });
  } catch {
    // 開けない: 戻す録音は無い
    return [];
  }
  const listed: { recording: PersistedRecording; release: () => void }[] = [];
  for (const recording of recordings.filter((one) => one.workspace === workspace).sort((a, b) => a.startedAt - b.startedAt)) {
    const lock = await acquireLock({ id: recording.id, ifAvailable: true });
    if (lock === null) continue;
    if (recording.chunks === 0) {
      await removePersisted({ id: recording.id, database });
      lock.release();
      await lock.released;
      continue;
    }
    listed.push({ recording, release: lock.release });
  }
  return listed;
};

/** 残した断片を連番の順に 1 つの音声につなぐ */
export const loadPersistedAudio = ({ recording, database = VOICE_DB_NAME }: { recording: PersistedRecording } & DatabaseOption): Promise<Blob> =>
  withDatabase({ database, run: async (db) => {
    const chunks = await requestDone(db.transaction(CHUNKS).objectStore(CHUNKS).getAll(chunkRange(recording.id)) as IDBRequest<PersistedChunk[]>);
    return new Blob(
      chunks.map((chunk) => chunk.data),
      { type: recording.mimeType },
    );
  } });

/** 向けた先がワークスペースの直下の 2 つの CLAUDE.md で、保存形式のバージョンが今の値でない録音か。同じ値が別のファイルを指すため、行き先が無いものとして扱う */
export const isOutdatedRuleRecording = ({ destination, version }: PersistedRecording): boolean =>
  "target" in destination && Object.values(RULES).some((rule) => rule.target === destination.target) && version !== RECORDING_FORMAT_VERSION;
