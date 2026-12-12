// 描画のライブラリの差し替え。mdmark は Markdown をそのまま HTML として入れ、marked と jsdiff は本物を使用する
import * as jsdiff from "diff";
import { marked } from "marked";

import type { LibraryName, LibraryState } from "@/shared/adapters/libraries";
import { defineFakeMdmarkElements } from "@/testing/mdmark-elements";

// mdmark の部品のカスタム要素は、mdmark を読み込んだときに登録される
if (typeof window !== "undefined") defineFakeMdmarkElements();

const mdmark = {
  mount: ({ el, markdown }: { el: HTMLElement; markdown: string }) => {
    el.innerHTML = markdown;
    return { destroy: () => undefined };
  },
};

const LOADED: Partial<Record<LibraryName, unknown>> = { mdmark, jsdiff, marked };

export const getLibrary = (name: LibraryName): unknown => LOADED[name] ?? null;
export const libraryState = (name: LibraryName): LibraryState["status"] => (name in LOADED ? "ready" : "failed");
export const useLibrary = (name: LibraryName): LibraryState => ({ status: libraryState(name), library: getLibrary(name) });
