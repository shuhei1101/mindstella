import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

/** 読み込みを手で完了・失敗させられる書体 */
type FakeFace = { status: FontFaceLoadStatus; loaded: Promise<unknown>; finish: () => void; fail: () => void };

const faceOf = (status: FontFaceLoadStatus = "unloaded"): FakeFace => {
  let resolve: (value: unknown) => void = () => undefined;
  let reject: (reason: Error) => void = () => undefined;
  const promise = new Promise<unknown>((onResolve, onReject) => {
    resolve = onResolve;
    reject = onReject;
  });
  const face: FakeFace = {
    status,
    loaded: promise,
    finish: () => {
      face.status = "loaded";
      resolve(face);
    },
    fail: () => {
      face.status = "error";
      reject(new Error("書体を取得できない"));
    },
  };
  if (status === "loaded") face.finish();
  return face;
};

/** 文書の書体の一覧。テストごとに中身を決める */
const faces = new Set<FakeFace>();

/** 溜まった描画の処理。`flush` で実行する */
let frames: (() => void)[] = [];

/** 書体の完了の通知を受け、次の描画まで進める */
const flush = async (): Promise<void> => {
  await new Promise((resolve) => { setTimeout(resolve, 0); });
  const queued = frames;
  frames = [];
  queued.forEach((frame) => { frame(); });
  await new Promise((resolve) => { setTimeout(resolve, 0); });
};

/** 書体の CSS の link 要素の load を発生させる（`load` は伝わらないため、文書では捕捉の段階で受ける） */
const loadStyles = (): void => {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  document.head.append(link);
  link.dispatchEvent(new Event("load"));
  link.remove();
};

/** 監視の状態を持つモジュールを、テストごとに読み込み直す */
const load = async () => {
  vi.resetModules();
  return import("@/shared/core/font-load");
};

beforeEach(() => {
  faces.clear();
  frames = [];
  vi.stubGlobal("requestAnimationFrame", (frame: () => void) => frames.push(frame));
  Object.defineProperty(document, "fonts", { value: faces, configurable: true });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("watchFonts", () => {
  // 書体が適用されるたびに呼ぶ（正常系）
  test("watch_fonts", async () => {
    // 準備
    const [first, second] = [faceOf(), faceOf()];
    faces.add(first).add(second);
    const { watchFonts } = await load();
    const onApplied = vi.fn();
    watchFonts(onApplied);
    await flush();
    const before = onApplied.mock.calls.length;
    // 実行
    first.finish();
    await flush();
    const afterFirst = onApplied.mock.calls.length;
    second.finish();
    await flush();
    // 検証
    expect([before, afterFirst, onApplied.mock.calls.length]).toEqual([0, 1, 2]);
  });

  // 同じ描画までに適用された分は 1 回にまとめる（正常系）
  test("watch_fonts_when_same_frame", async () => {
    // 準備
    const [first, second] = [faceOf(), faceOf()];
    faces.add(first).add(second);
    const { watchFonts } = await load();
    const onApplied = vi.fn();
    watchFonts(onApplied);
    // 実行
    first.finish();
    second.finish();
    await flush();
    await flush();
    // 検証
    expect(onApplied).toHaveBeenCalledTimes(1);
  });

  // 監視を始めた後に CSS が届いて増えた書体も通知し、CSS が 2 回届いても重ねない（正常系）
  test("watch_fonts_when_styles_loaded", async () => {
    // 準備
    const { watchFonts } = await load();
    const onApplied = vi.fn();
    watchFonts(onApplied);
    loadStyles();
    await flush();
    const added = faceOf();
    faces.add(added);
    loadStyles();
    await flush();
    // 実行
    added.finish();
    await flush();
    await flush();
    // 検証
    expect(onApplied).toHaveBeenCalledTimes(1);
  });

  // CSS が届いた時点で適用済みの書体も通知する（正常系）
  test("watch_fonts_when_applied_with_styles", async () => {
    // 準備
    const { watchFonts } = await load();
    const onApplied = vi.fn();
    watchFonts(onApplied);
    faces.add(faceOf("loaded"));
    // 実行
    loadStyles();
    await flush();
    await flush();
    // 検証
    expect(onApplied).toHaveBeenCalledTimes(1);
  });

  // 監視を始めた時点で適用済みの書体は通知しない（正常系）
  test("watch_fonts_when_already_applied", async () => {
    // 準備
    faces.add(faceOf("loaded"));
    const { watchFonts } = await load();
    const onApplied = vi.fn();
    // 実行
    watchFonts(onApplied);
    await flush();
    await flush();
    // 検証
    expect(onApplied).not.toHaveBeenCalled();
  });

  // 取得に失敗した書体では呼ばず、処理されない失敗も残さない（異常系）
  test("watch_fonts_when_failed", async () => {
    // 準備
    const [failed, other] = [faceOf(), faceOf()];
    faces.add(failed).add(other);
    const { watchFonts } = await load();
    const onApplied = vi.fn();
    watchFonts(onApplied);
    // 実行
    failed.fail();
    await flush();
    const afterFailed = onApplied.mock.calls.length;
    other.finish();
    await flush();
    // 検証
    expect([afterFailed, onApplied.mock.calls.length]).toEqual([0, 1]);
  });

  // 監視を終えた処理だけを呼ばなくする（正常系）
  test("watch_fonts_when_stopped", async () => {
    // 準備
    const face = faceOf();
    faces.add(face);
    const { watchFonts } = await load();
    const [stopped, kept] = [vi.fn(), vi.fn()];
    const stop = watchFonts(stopped);
    watchFonts(kept);
    // 実行
    stop();
    face.finish();
    await flush();
    // 検証
    expect([stopped.mock.calls.length, kept.mock.calls.length]).toEqual([0, 1]);
  });
});
