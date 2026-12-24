// ストーリーで、描画のライブラリの読み込みを、途中か失敗のままにする
import { delay, http, HttpResponse } from "msw";

import { LIBRARIES, loadLibrary, resetLibrariesForTest, setMdmarkImportForTest, type LibraryName } from "@/shared/adapters/libraries";
import { worker } from "@/testing/msw/browser";

/** 前のストーリーが読み込んだライブラリと、読み込みの状態を削除する */
const clearLoaded = (name: LibraryName): void => {
  resetLibrariesForTest();
  if (name !== "mdmark") Reflect.deleteProperty(window, LIBRARIES[name].global);
};

/** 回るアイコンを止める。角度が撮影のたびに変わり、基準の画像と比べられなくなるため。戻り値を呼ぶと元に戻す */
const freezeLoaders = (): (() => void) => {
  const style = document.createElement("style");
  style.textContent = ".mantine-Loader-root, .mantine-Loader-root::after { animation: none !important; }";
  document.head.append(style);
  return () => {
    style.remove();
  };
};

/** 動かさないタイマーの長さの下限ミリ秒。文言の切り替えと待ちの上限のタイマーのみが該当する */
const LONG_TIMER_MS = 5000;

/** 長いタイマーを動かさず、描いた時点の段階を保つ。撮影がページの読み込みの完了を待つ間に、文言や失敗の表示へ替わるため。戻り値を呼ぶと元に戻す */
const holdLongTimers = (): (() => void) => {
  const original = window.setTimeout.bind(window);
  window.setTimeout = ((handler: () => void, timeout?: number) => ((timeout ?? 0) >= LONG_TIMER_MS ? 0 : original(handler, timeout))) as typeof window.setTimeout;
  return () => {
    window.setTimeout = original;
  };
};

/** `elapsed` ミリ秒前に始めたことにして、ライブラリの読み込みを始める */
const startEarlier = ({ name, elapsed }: { name: LibraryName; elapsed: number }): void => {
  const now = performance.now();
  Object.defineProperty(performance, "now", { configurable: true, value: () => now - elapsed });
  void loadLibrary(name);
  Reflect.deleteProperty(performance, "now");
};

/** ライブラリの読み込みを終わらせず、回るアイコンと段階を止める。`elapsed` は、描く時点で読み込みを始めてから過ぎているミリ秒。戻り値を呼ぶと、読み込みの状態を削除して元に戻す */
export const stallLibrary = ({ name, elapsed }: { name: LibraryName; elapsed: number }): (() => void) => {
  clearLoaded(name);
  if (name === "mdmark") setMdmarkImportForTest(() => new Promise(() => undefined));
  else
    worker.use(
      http.get(LIBRARIES[name].url, async () => {
        await delay("infinite");
      }),
    );
  const releaseTimers = holdLongTimers();
  startEarlier({ name, elapsed });
  const unfreeze = freezeLoaders();
  return () => {
    releaseTimers();
    unfreeze();
    resetLibrariesForTest();
  };
};

/** ライブラリの読み込みを失敗にする。戻り値を呼ぶと、読み込みの状態を削除して元に戻す */
export const failLibrary = (name: LibraryName): (() => void) => {
  clearLoaded(name);
  if (name === "mdmark") setMdmarkImportForTest(() => Promise.reject(new Error(name)));
  else worker.use(http.get(LIBRARIES[name].url, () => HttpResponse.error()));
  return resetLibrariesForTest;
};
