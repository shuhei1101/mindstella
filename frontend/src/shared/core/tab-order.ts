// 概要を除くタブの並び（既定の並びと、端末の上書きを当てた並び）
import type { Kind } from "@/shared/core/kinds";

/** 並び順を変えられるタブ（「外部」は資料と一緒に表示し、「CLAUDE.md」は常に表示する） */
export type MovableTab = Kind | "external" | "claude-md";

/** 既定の並び */
export const DEFAULT_TAB_ORDER: readonly MovableTab[] = ["decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"];

/** 端末に残した並び順を当てた並び（知らない値と重複を除外し、並び順に無いタブは末尾に既定の並びの順で出す）。配列でない値は、並び順が無いものとして扱う */
export const orderedTabs = (saved: unknown): MovableTab[] => {
  const known = [...new Set<unknown>(Array.isArray(saved) ? saved : [])].flatMap((key) => DEFAULT_TAB_ORDER.filter((tab) => tab === key));
  return [...known, ...DEFAULT_TAB_ORDER.filter((tab) => !known.includes(tab))];
};

/** タブを移した並び（移す先は 0 始まりで、両端に収める） */
export const moveTab = ({ order, tab, to }: { order: readonly MovableTab[]; tab: MovableTab; to: number }): MovableTab[] => {
  const rest = order.filter((one) => one !== tab);
  const at = Math.max(0, Math.min(to, rest.length));
  return [...rest.slice(0, at), tab, ...rest.slice(at)];
};

/** 既定の並びと同じか */
export const isDefaultTabOrder = (order: readonly MovableTab[]): boolean => order.join() === DEFAULT_TAB_ORDER.join();
