// ストーリーで、描画のライブラリの mdmark の読み込みを、途中か失敗のままにする
import { resetLibrariesForTest, setMdmarkImportForTest } from "@/shared/adapters/libraries";

/** mdmark の読み込みを終わらせない。戻り値を呼ぶと、読み込みの状態を削除して元に戻す */
export const stallMdmark = (): (() => void) => {
  resetLibrariesForTest();
  setMdmarkImportForTest(() => new Promise(() => undefined));
  return resetLibrariesForTest;
};

/** mdmark の読み込みを失敗にする。戻り値を呼ぶと、読み込みの状態を削除して元に戻す */
export const failMdmark = (): (() => void) => {
  resetLibrariesForTest();
  setMdmarkImportForTest(() => Promise.reject(new Error("mdmark")));
  return resetLibrariesForTest;
};
