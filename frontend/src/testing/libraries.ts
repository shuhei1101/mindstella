// 描画のライブラリの差し替え。mdmark は Markdown をそのまま HTML として入れ、marked と jsdiff は本物を使用する
import * as jsdiff from "diff";
import { marked } from "marked";

import { useSyncExternalStore } from "react";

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

/** 読み込みの途中にしているライブラリ */
const held = new Set<LibraryName>();
const listeners = new Set<() => void>();

/** ライブラリを読み込みの途中にする */
export const holdLibraries = (names: LibraryName[]): void => {
  for (const name of names) held.add(name);
};

/** 読み込みに失敗したことにしているライブラリ */
const failed = new Set<LibraryName>();

/** ライブラリの読み込みを失敗にする */
export const failLibraries = (names: LibraryName[]): void => {
  for (const name of names) failed.add(name);
};

/** 途中・失敗にしたライブラリの読み込みを全て終え、使用する部品に通知する */
export const releaseLibraries = (): void => {
  held.clear();
  failed.clear();
  for (const listener of listeners) listener();
};

const subscribe = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export const libraryState = (name: LibraryName): LibraryState["status"] => (held.has(name) ? "loading" : name in LOADED && !failed.has(name) ? "ready" : "failed");
export const useLibrary = (name: LibraryName): LibraryState => ({ status: useSyncExternalStore(subscribe, () => libraryState(name)), library: getLibrary(name) });
