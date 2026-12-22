// ストーリーで、描画のライブラリの読み込みを、途中か失敗のままにする
import { delay, http, HttpResponse } from "msw";

import { LIBRARIES, resetLibrariesForTest, setMdmarkImportForTest, type LibraryName } from "@/shared/adapters/libraries";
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

/** ライブラリの読み込みを終わらせず、回るアイコンを止める。戻り値を呼ぶと、読み込みの状態を削除して元に戻す */
export const stallLibrary = (name: LibraryName): (() => void) => {
  clearLoaded(name);
  if (name === "mdmark") setMdmarkImportForTest(() => new Promise(() => undefined));
  else
    worker.use(
      http.get(LIBRARIES[name].url, async () => {
        await delay("infinite");
      }),
    );
  const unfreeze = freezeLoaders();
  return () => {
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
