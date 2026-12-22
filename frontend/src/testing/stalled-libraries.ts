// ストーリーで、描画のライブラリの読み込みを、途中か失敗のままにする
import { delay, http, HttpResponse } from "msw";

import { LIBRARIES, resetLibrariesForTest, setMdmarkImportForTest, type LibraryName } from "@/shared/adapters/libraries";
import { worker } from "@/testing/msw/browser";

/** 前のストーリーが読み込んだライブラリと、読み込みの状態を削除する */
const clearLoaded = (name: LibraryName): void => {
  resetLibrariesForTest();
  if (name !== "mdmark") Reflect.deleteProperty(window, LIBRARIES[name].global);
};

/** ライブラリの読み込みを終わらせない。戻り値を呼ぶと、読み込みの状態を削除して元に戻す */
export const stallLibrary = (name: LibraryName): (() => void) => {
  clearLoaded(name);
  if (name === "mdmark") setMdmarkImportForTest(() => new Promise(() => undefined));
  else
    worker.use(
      http.get(LIBRARIES[name].url, async () => {
        await delay("infinite");
      }),
    );
  return resetLibrariesForTest;
};

/** ライブラリの読み込みを失敗にする。戻り値を呼ぶと、読み込みの状態を削除して元に戻す */
export const failLibrary = (name: LibraryName): (() => void) => {
  clearLoaded(name);
  if (name === "mdmark") setMdmarkImportForTest(() => Promise.reject(new Error(name)));
  else worker.use(http.get(LIBRARIES[name].url, () => HttpResponse.error()));
  return resetLibrariesForTest;
};
