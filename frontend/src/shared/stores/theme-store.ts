// ライト / ダーク。端末の保存領域のキーの `theme` だけを読み書きし、他のキーは残す
import { create } from "zustand";

import { workspaceKey } from "@/shared/core/workspace-path";

export type Theme = "light" | "dark";

/** 端末の保存領域のキー（読み書きは workspaceKey で末尾にワークスペースの ID を付ける） */
export const PREFS_KEY = "mindmap-preview";

/** 保存領域の値の JSON（読み込めなければ空） */
const readPrefs = (): Record<string, unknown> => {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(workspaceKey({ key: PREFS_KEY })) ?? "{}");
    return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
};

/** 保存領域の `theme`、無ければ OS の設定 */
const initialTheme = (): Theme => {
  const saved = readPrefs()["theme"];
  if (saved === "light" || saved === "dark") return saved;
  // matchMedia を持たない環境（jsdom）はライト
  const prefersDark = typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
  return prefersDark ? "dark" : "light";
};

/** 文書にテーマを適用する */
const applyTheme = (theme: Theme): void => {
  document.documentElement.dataset["theme"] = theme;
};

type ThemeState = {
  theme: Theme;
  /** テーマを書き換え、保存領域の `theme` だけを書き換えて残す */
  setTheme: (theme: Theme) => void;
  /** 保存領域の `theme` を削除し、OS の設定のテーマに戻す */
  clearTheme: () => void;
};

export const useThemeStore = create<ThemeState>()((set) => {
  const theme = initialTheme();
  applyTheme(theme);
  return {
    theme,
    setTheme: (next) => {
      localStorage.setItem(workspaceKey({ key: PREFS_KEY }), JSON.stringify({ ...readPrefs(), theme: next }));
      applyTheme(next);
      set({ theme: next });
    },
    clearTheme: () => {
      localStorage.setItem(workspaceKey({ key: PREFS_KEY }), JSON.stringify({ ...readPrefs(), theme: null }));
      const next = initialTheme();
      applyTheme(next);
      set({ theme: next });
    },
  };
});
