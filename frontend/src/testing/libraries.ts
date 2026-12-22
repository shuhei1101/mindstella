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

/** `completeLibrary` で読み込みを終えたライブラリ */
const completed = new Map<LibraryName, unknown>();

export const getLibrary = (name: LibraryName): unknown => completed.get(name) ?? LOADED[name] ?? null;

/** 読み込みの途中にしているライブラリと、途中にした時刻 */
const held = new Map<LibraryName, number>();
const listeners = new Set<() => void>();

/** ライブラリを読み込みの途中にする */
export const holdLibraries = (names: LibraryName[]): void => {
  for (const name of names) held.set(name, performance.now());
};

/** 読み込みに失敗したことにしているライブラリ */
const failed = new Set<LibraryName>();

/** ライブラリの読み込みを失敗にする */
export const failLibraries = (names: LibraryName[]): void => {
  for (const name of names) failed.add(name);
};

/** 途中にした 1 つのライブラリの読み込みを、指定したライブラリで終え、使用する部品に通知する。ほかのライブラリの途中・失敗は変えない */
export const completeLibrary = ({ name, library }: { name: LibraryName; library: unknown }): void => {
  held.delete(name);
  completed.set(name, library);
  for (const listener of listeners) listener();
};

/** 途中・失敗・読み込み済みにしたライブラリの指定を全て解除し、使用する部品に通知する */
export const releaseLibraries = (): void => {
  held.clear();
  failed.clear();
  completed.clear();
  for (const listener of listeners) listener();
};

const subscribe = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export const libraryState = (name: LibraryName): LibraryState["status"] => {
  if (held.has(name)) return "loading";
  return !failed.has(name) && (name in LOADED || completed.has(name)) ? "ready" : "failed";
};
export const useLibrary = (name: LibraryName): LibraryState => ({ status: useSyncExternalStore(subscribe, () => libraryState(name)), library: getLibrary(name) });

/** 途中にしたライブラリのうち、最も早く途中にした時刻を返却する。途中のものが無ければ null */
export const useLibraryWait = (names: LibraryName[]): number | null =>
  useSyncExternalStore(subscribe, () => {
    const starts = names.flatMap((name) => held.get(name) ?? []);
    return starts.length === 0 ? null : Math.min(...starts);
  });

/** ライブラリの読み込みを待つ。途中にした名前は、読み込みを終えるまで解決しない */
export const loadLibrary = (name: LibraryName): Promise<unknown> =>
  new Promise((resolve) => {
    const settle = (): void => {
      if (held.has(name)) return;
      listeners.delete(settle);
      resolve(getLibrary(name));
    };
    listeners.add(settle);
    settle();
  });
