import { afterEach, describe, expect, test, vi } from "vitest";

import { beginPersist, isOutdatedRuleRecording, listPersisted, loadPersistedAudio, removePersisted, VOICE_LOCK_PREFIX, type PersistedRecording } from "@/shared/adapters/voice-persist";

/** テストごとに一意のデータベースの名前 */
const uniqueDatabase = (): string => `mindstella-voice-test-${crypto.randomUUID()}`;

/** 作ったデータベース（テストの後に削除する） */
const created: string[] = [];

afterEach(() => {
  vi.restoreAllMocks();
  for (const name of created.splice(0)) indexedDB.deleteDatabase(name);
});

/** IDBRequest の結果を待つ */
const done = <T>(request: IDBRequest<T>): Promise<T> =>
  new Promise<T>((resolve, reject) => {
    request.onsuccess = () => { resolve(request.result); };
    request.onerror = () => { reject(request.error ?? new Error("IndexedDB の要求に失敗した")); };
  });

/** モジュールと同じ構造のデータベースを開く */
const openRaw = async (database: string): Promise<IDBDatabase> => {
  const request = indexedDB.open(database, 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore("recordings", { keyPath: "id" });
    request.result.createObjectStore("chunks", { keyPath: ["id", "seq"] });
  };
  return done(request);
};

/** recordings の全件 */
const rawRecordings = async (database: string): Promise<PersistedRecording[]> => {
  const db = await openRaw(database);
  const rows = await done(db.transaction("recordings").objectStore("recordings").getAll() as IDBRequest<PersistedRecording[]>);
  db.close();
  return rows;
};

/** chunks の全件 */
const rawChunks = async (database: string): Promise<{ id: string; seq: number; data: ArrayBuffer }[]> => {
  const db = await openRaw(database);
  const rows = await done(db.transaction("chunks").objectStore("chunks").getAll() as IDBRequest<{ id: string; seq: number; data: ArrayBuffer }[]>);
  db.close();
  return rows;
};

/** 録音を 1 件と断片をデータベースへ直接残す */
const seed = async ({ database, recording, chunks = [] }: { database: string; recording: PersistedRecording; chunks?: readonly string[] }): Promise<void> => {
  const data = await Promise.all(chunks.map((text) => new Blob([text]).arrayBuffer()));
  const db = await openRaw(database);
  const transaction = db.transaction(["recordings", "chunks"], "readwrite");
  transaction.objectStore("recordings").put(recording);
  for (const [seq, buffer] of data.entries()) transaction.objectStore("chunks").put({ id: recording.id, seq, data: buffer });
  await new Promise<void>((resolve, reject) => {
    transaction.oncomplete = () => { resolve(); };
    transaction.onerror = () => { reject(transaction.error ?? new Error("IndexedDB のトランザクションに失敗した")); };
  });
  db.close();
};

/** ワークスペース W1 の D-1 への録音 */
const recordingOf = (overrides: Partial<PersistedRecording>): PersistedRecording => ({
  id: "A",
  workspace: "W1",
  key: "D-1#",
  destination: { target: "D-1", loc: null },
  view: "panel",
  label: "D-1 へのコメント",
  selection: { start: 0, end: 0 },
  mimeType: "audio/webm",
  phase: "recording",
  elapsed: 1,
  bytes: 3,
  chunks: 1,
  startedAt: 1,
  ...overrides,
});

/** 別のタブが録音中のロックを持つ（返却した関数で解く） */
const holdLock = (id: string): (() => Promise<void>) => {
  let release!: () => void;
  const held = navigator.locks.request(`${VOICE_LOCK_PREFIX}${id}`, () => new Promise<void>((resolve) => (release = resolve)));
  return async () => {
    release();
    await held;
  };
};

/** beginPersist の meta */
const META = { workspace: "W1", key: "D-1#", destination: { target: "D-1", loc: null }, view: "panel", label: "D-1 へのコメント", selection: { start: 0, end: 0 }, mimeType: "audio/webm" } as const;

describe("beginPersist", () => {
  // 断片を連番で残し、進みを書き換える（正常系）
  test("begin_persist", async () => {
    // 準備
    const database = uniqueDatabase();
    created.push(database);
    // 実行
    const handle = await beginPersist({ meta: META, database });
    if (handle === null) throw new Error("残せない");
    const first = await handle.append({ chunk: new Blob(["abc"]), progress: { phase: "recording", elapsed: 1 } });
    const second = await handle.append({ chunk: new Blob(["def"]), progress: { phase: "recording", elapsed: 2 } });
    await handle.update({ phase: "paused", elapsed: 2 });
    // 検証
    expect([first, second]).toEqual(["saved", "saved"]);
    const [recording] = await rawRecordings(database);
    expect(recording).toMatchObject({ id: handle.id, chunks: 2, bytes: 6, phase: "paused", elapsed: 2, view: "panel", version: 2 });
    if (recording === undefined) throw new Error("録音が無い");
    const audio = await loadPersistedAudio({ recording, database });
    expect(audio.size).toBe(6);
    expect(audio.type).toBe("audio/webm");
    await handle.remove();
  });

  // 上限を超える断片から残さない（異常系）
  test("begin_persist_when_over_limit", async () => {
    // 準備
    const database = uniqueDatabase();
    created.push(database);
    const handle = await beginPersist({ meta: META, database, limit: 6 });
    if (handle === null) throw new Error("残せない");
    // 実行
    const results = [
      await handle.append({ chunk: new Blob(["abc"]), progress: { phase: "recording", elapsed: 1 } }),
      await handle.append({ chunk: new Blob(["def"]), progress: { phase: "recording", elapsed: 2 } }),
      await handle.append({ chunk: new Blob(["g"]), progress: { phase: "recording", elapsed: 3 } }),
      await handle.append({ chunk: new Blob(["h"]), progress: { phase: "recording", elapsed: 4 } }),
    ];
    // 検証
    expect(results).toEqual(["saved", "saved", "over-limit", "over-limit"]);
    expect((await rawChunks(database)).map((chunk) => chunk.seq)).toEqual([0, 1]);
    await handle.remove();
  });

  // IndexedDB を開けないときは null を返却し、ロックを残さない（異常系）
  test("begin_persist_when_unavailable", async () => {
    // 準備
    vi.spyOn(indexedDB, "open").mockImplementation(() => {
      throw new DOMException("x", "InvalidStateError");
    });
    // 実行
    const handle = await beginPersist({ meta: META, database: uniqueDatabase() });
    // 検証
    expect(handle).toBeNull();
    const { held = [] } = await navigator.locks.query();
    expect(held.filter((lock) => lock.name?.startsWith(VOICE_LOCK_PREFIX) === true)).toEqual([]);
  });
});

describe("listPersisted", () => {
  // 開いたワークスペースの、ロックを取れる録音だけを始めた順に返却する（正常系）
  test("list_persisted", async () => {
    // 準備
    const database = uniqueDatabase();
    created.push(database);
    await seed({ database, recording: recordingOf({ id: "B", startedAt: 2 }), chunks: ["b"] });
    await seed({ database, recording: recordingOf({ id: "A", startedAt: 1 }), chunks: ["a"] });
    await seed({ database, recording: recordingOf({ id: "C", startedAt: 3 }), chunks: ["c"] });
    await seed({ database, recording: recordingOf({ id: "E", startedAt: 4, chunks: 0, bytes: 0 }) });
    await seed({ database, recording: recordingOf({ id: "D", workspace: "W2", startedAt: 0 }), chunks: ["d"] });
    const releaseC = holdLock("C");
    const releaseE = holdLock("E");
    // 実行
    const listed = await listPersisted({ workspace: "W1", database });
    // 検証
    expect(listed.map((entry) => entry.recording.id)).toEqual(["A", "B"]);
    expect((await rawRecordings(database)).map((recording) => recording.id).sort()).toEqual(["A", "B", "C", "D", "E"]);
    for (const entry of listed) entry.release();
    await releaseC();
    await releaseE();
  });

  // 断片が 0 個の録音は削除して返却しない（正常系）
  test("list_persisted_when_empty_chunks", async () => {
    // 準備
    const database = uniqueDatabase();
    created.push(database);
    await seed({ database, recording: recordingOf({ id: "A", chunks: 0, bytes: 0 }) });
    // 実行
    const listed = await listPersisted({ workspace: "W1", database });
    // 検証
    expect(listed).toEqual([]);
    expect(await rawRecordings(database)).toEqual([]);
  });
});

describe("loadPersistedAudio", () => {
  // 連番の順につなぐ（正常系）
  test("load_persisted_audio", async () => {
    // 準備
    const database = uniqueDatabase();
    created.push(database);
    const recording = recordingOf({ id: "A", chunks: 2, bytes: 6 });
    await seed({ database, recording, chunks: ["abc", "def"] });
    // 実行
    const audio = await loadPersistedAudio({ recording, database });
    // 検証
    expect(await audio.text()).toBe("abcdef");
    expect(audio.type).toBe("audio/webm");
  });
});

describe("removePersisted", () => {
  // その録音だけを削除する（正常系）
  test("remove_persisted", async () => {
    // 準備
    const database = uniqueDatabase();
    created.push(database);
    await seed({ database, recording: recordingOf({ id: "A" }), chunks: ["a"] });
    await seed({ database, recording: recordingOf({ id: "B" }), chunks: ["b"] });
    // 実行
    await removePersisted({ id: "A", database });
    // 検証
    expect((await rawRecordings(database)).map((recording) => recording.id)).toEqual(["B"]);
    expect((await rawChunks(database)).map((chunk) => chunk.id)).toEqual(["B"]);
  });
});

describe("isOutdatedRuleRecording", () => {
  // ルールへの録音のみ、バージョンで判定する（正常系）
  test.each([
    { target: "local-rule", version: undefined, expected: true },
    { target: "local-rule", version: 1, expected: true },
    { target: "local-rule", version: 2, expected: false },
    { target: "workspace-rule", version: undefined, expected: true },
    { target: "workspace-rule", version: 1, expected: true },
    { target: "workspace-rule", version: 2, expected: false },
    { target: "D-1", version: undefined, expected: false },
    { target: "D-1", version: 1, expected: false },
    { target: "D-1", version: 2, expected: false },
  ])("is_outdated_rule_recording ($target, $version)", ({ target, version, expected }) => {
    // 準備
    const recording = recordingOf({ destination: { target, loc: null }, ...(version === undefined ? {} : { version }) });
    // 実行・検証
    expect(isOutdatedRuleRecording(recording)).toBe(expected);
  });
});
