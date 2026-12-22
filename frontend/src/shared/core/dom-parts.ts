// mdmark が描いた本文の中へ追加する要素の組み立て（React の外部の DOM に手を入れる処理だけが使用する）
import { ChevronRight, CircleSmall, Copy, createElement, Flag, Hash, Info, Maximize2, Mic, Star, TriangleAlert, type IconNode } from "lucide";

type Attr = string | number | boolean | null | undefined | ((event: MouseEvent) => void);

/** 要素を作り、属性とイベントのリスナーを付け、子を並べる */
export const h = ({ tag, attrs = {}, children = [] }: { tag: string; attrs?: Record<string, Attr>; children?: (Node | string | null | undefined)[] }): HTMLElement => {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (typeof value === "function") element.addEventListener(name.slice(2), value as EventListener);
    else if (value === true) element.setAttribute(name, "");
    else if (value !== null && value !== undefined && value !== false) element.setAttribute(name, String(value));
  }
  element.append(...children.filter((child) => child !== null && child !== undefined));
  return element;
};

/** 本文の中の道具のアイコン。画面のアイコン（`Icon`）と同じ用途は同じ絵にする */
const MARKUP_ICONS = {
  hash: Hash,
  expand: Maximize2,
  copy: Copy,
  chev: ChevronRight,
  info: Info,
  star: Star,
  flag: Flag,
  alert: TriangleAlert,
  changed: CircleSmall,
  mic: Mic,
} satisfies Record<string, IconNode>;

/** 本文の中の道具のアイコンの名前 */
export type MarkupIconName = keyof typeof MARKUP_ICONS;

/** 装飾のアイコンの SVG を作る。大きさと線の太さは画面のアイコン（`Icon`）と統一する */
export const markupIcon = (name: MarkupIconName): SVGElement =>
  createElement(MARKUP_ICONS[name], { class: "icon", width: 16, height: 16, "stroke-width": 1.75, "aria-hidden": "true" });
