/* eslint-disable @typescript-eslint/no-non-null-assertion -- 正規表現の捕捉と描いた直後の要素を指す */
// 本文のマーカーのツールチップ
import { HTML_BODY_ATTR } from "@/shared/core/body-render";
import { findQuoteRange, hashWith, highlightBlockOf, MARK_KINDS, RANGE_DIFF_CLASS, TERM_TIP_ID, VALUE_KEY_ATTR } from "@/shared/core/body-links";
import { h } from "@/shared/core/dom-parts";
import { isReturnedFocus } from "@/shared/core/focus-targets";
import { watchFonts } from "@/shared/core/font-load";
import { highlightFrameQuote } from "@/shared/core/html-frame";
import { revealHeading } from "@/shared/core/markdown-decorate";
import { isRendered } from "@/shared/core/minimap";
import { KIND_SPECS, type Kind } from "@/shared/core/kinds";
import { type Item, type Location, type RecordIndex } from "@/shared/core/records";
import { statusMarkElement } from "@/shared/core/status-marks";
import type { LookupThread } from "@/shared/core/thread-ids";
import { isTouchInput } from "@/shared/lib/pointer-input";

/** ツールチップに並べる項目（種類と項目）。`item` は項目の ID のリンク・ボタンの 1 件で、`itemKind` にその項目の種類を持つ */
export type TermTipEntry =
  | { kind: Kind; item: Item }
  | { kind: "item"; itemKind: Kind; item: Item }
  | { kind: "thread"; id: string; title: string; status: "open" | "closed" | undefined };

/** 本文のマーカーのツールチップの引数 */
export type TermTipProps = {
  /** マーカーの単語に一致した項目。用語 → 資料 → 調査の順。開いている項目自身と取り下げた資料・調査は含めない（取り下げた用語は含める） */
  entries: TermTipEntry[];
  /** 本文のマーカーの要素。配置先とフォーカスの戻し先 */
  anchor: HTMLElement;
  /** 押して残した状態か。真のときは外を押すと閉じる */
  pinned?: boolean;
  on: {
    /** 中の項目のリンクを押した（項目の ID）。使用する側がツールチップを閉じ、その項目へ移る */
    open: (id: string) => void;
    /** 閉じる操作があった（Esc・押して残した状態での外側の押下・中からフォーカスが外へ出た） */
    close: () => void;
  };
};

/** マーカーから項目へ直接移る種類か（ほかの種類にも一致したマーカーはツールチップで移る先を選ぶ） */
const isDirectLink = (kind: Kind): boolean => KIND_SPECS[kind].view.mark?.direct_link === true;

/** マーカーとの間の空きと、画面の端から内側に収める幅（px） */
const TIP_GAP = 6;
const SCREEN_EDGE = 8;

/** 要素の中のフォーカスできる要素 */
const focusablesIn = (parent: ParentNode): HTMLElement[] => {
  return [...parent.querySelectorAll<HTMLElement>("a[href], button, [tabindex]:not([tabindex='-1'])")].filter(
    (node) => node.closest("[hidden]") === null,
  );
};

/** 項目 1 件。用語は用語・ID・意味、資料・調査はタイトル・ID・説明（無ければ出さない） */
const tipItem = ({ entry }: { entry: Exclude<TermTipEntry, { kind: "thread" }> }): HTMLElement => {
  const { item } = entry;
  // 本文のマーカーの種類はその照合の説明のキー、項目の ID のリンクは説明
  const textKey = entry.kind === "item" ? "description" : (KIND_SPECS[entry.kind].view.mark?.text_key ?? "description");
  const text = item[textKey];
  return h({
    tag: "li",
    attrs: { class: "tt-item" },
    children: [
      h({
        tag: "span",
        attrs: { class: "tt-head" },
        children: [
          h({ tag: "a", attrs: { class: "tt-link", href: hashWith({ id: item.id, heading: null }), "data-id": item.id }, children: [item.title] }),
          h({ tag: "span", attrs: { class: "mono" }, children: [item.id] }),
        ],
      }),
      text === undefined || text === "" ? null : h({ tag: "span", attrs: { class: "tt-body" }, children: [text] }),
    ],
  });
};

/** 用語と資料・調査を含むツールチップの中身。種類ごとの見出し（種類名と件数）とリストに分ける */
const groupedContent = (entries: TermTipEntry[]): HTMLElement[] => {
  return MARK_KINDS.map(({ kind }) => ({ kind, entries: entries.filter((entry): entry is Extract<TermTipEntry, { kind: Kind }> => entry.kind === kind) }))
    .filter((group) => group.entries.length > 0)
    .map((group) =>
      h({
        tag: "div",
        attrs: { class: "tt-group" },
        children: [
          h({
            tag: "p",
            attrs: { class: "tt-kind", id: `tt-kind-${group.kind}` },
            children: [KIND_SPECS[group.kind].view.mark?.label, " ", h({ tag: "span", attrs: { class: "tt-n" }, children: [String(group.entries.length)] })],
          }),
          h({
            tag: "ul",
            attrs: { class: "tt-items", "aria-labelledby": `tt-kind-${group.kind}` },
            children: group.entries.map((entry) => tipItem({ entry })),
          }),
        ],
      }),
    );
};

/** 項目の ID のツールチップの中身。1 行目にタイトルと ID、2 行目に種類と状態のマーカー・状態名（状態を持たない種類は種類だけ、取り下げた項目は末尾に「取り下げ」） */
const itemContent = ({ item, itemKind }: { item: Item; itemKind: Kind }): HTMLElement[] => {
  const separator = (): HTMLElement => h({ tag: "span", attrs: { "aria-hidden": "true" }, children: ["・"] });
  const status = item.status === undefined ? [] : [separator(), statusMarkElement(item.status), h({ tag: "span", children: [item.status] })];
  const withdrawn = item.withdrawn === true ? [separator(), h({ tag: "span", children: ["取り下げ"] })] : [];
  return [
    h({ tag: "span", attrs: { class: "tt-head" }, children: [item.title, h({ tag: "span", attrs: { class: "mono" }, children: [item.id] })] }),
    h({ tag: "span", attrs: { class: "tt-body" }, children: [h({ tag: "span", attrs: { class: "tt-meta" }, children: [KIND_SPECS[itemKind].label, ...status, ...withdrawn] })] }),
  ];
};

/** スレッドの状態 → 状態名と、同じ構造のマーカーを持つ項目の状態 */
const THREAD_STATES = { open: { label: "オープン", mark: "未決定" }, closed: { label: "クローズ", mark: "完了" } } as const satisfies Record<"open" | "closed", { label: string; mark: string }>;

/** スレッドの ID のツールチップの中身。1 行目にタイトルと ID、2 行目に「スレッド」と状態のマーカー・状態名 */
const threadContent = ({ id, title, status }: { id: string; title: string; status: "open" | "closed" | undefined }): HTMLElement[] => {
  const state = status === undefined ? [] : [h({ tag: "span", attrs: { "aria-hidden": "true" }, children: ["・"] }), statusMarkElement(THREAD_STATES[status].mark), h({ tag: "span", children: [THREAD_STATES[status].label] })];
  return [
    h({ tag: "span", attrs: { class: "tt-head" }, children: [title, h({ tag: "span", attrs: { class: "mono" }, children: [id] })] }),
    h({ tag: "span", attrs: { class: "tt-body" }, children: [h({ tag: "span", attrs: { class: "tt-meta" }, children: ["スレッド", ...state] })] }),
  ];
};

/** ツールチップと、出す位置と高さを決める関数を返却する */
const createTip = ({ entries, anchor, pinned = false, on }: TermTipProps): { tip: HTMLElement; place: () => void } => {
  // 用語 2 件以上か、資料・調査を含むときは、種類ごとの見出しとリンクで並べる（項目の ID の 1 件はリンクを持たない）
  const first = entries[0]!;
  const multi = first.kind !== "item" && first.kind !== "thread" && (entries.length > 1 || entries.some((entry) => entry.kind === "item" || entry.kind === "thread" || !isDirectLink(entry.kind)));
  const tip = h({
    tag: "div",
    attrs: {
      id: TERM_TIP_ID,
      class: multi ? "term-tip is-multi" : "term-tip",
      // リンクを持たないツールチップは tooltip の役割にし（開いた後に中身が収まらなければ region に変える）、リンクを持つ方はマーカーの aria-details で指す
      role: multi ? null : "tooltip",
      popover: "manual",
    },
  });
  if (first.kind === "thread") {
    tip.append(...threadContent(first));
  } else if (first.kind === "item") {
    tip.append(...itemContent(first));
  } else if (multi) {
    tip.append(...groupedContent(entries));
  } else {
    // 用語 1 件だけに一致したマーカーは、用語・ID・意味だけを出す
    const term = first.item;
    tip.append(
      h({ tag: "span", attrs: { class: "tt-head" }, children: [term.title, h({ tag: "span", attrs: { class: "mono" }, children: [term.id] })] }),
      h({ tag: "span", attrs: { class: "tt-body" }, children: [term.meaning ?? ""] }),
    );
  }

  // リンクを持たないツールチップの読み上げの名前にするタイトル
  const label = first.kind === "thread" ? first.title : first.item.title;

  /** リンクを持たないツールチップの役割と、マーカーの参照を決める。中身が高さに収まらない場合は、フォーカスしてキーボードでスクロールできる領域にする */
  const applyRole = (): void => {
    // 中にフォーカスがある間は、フォーカスを失わないよう役割を変えない
    if (multi || tip.contains(document.activeElement)) return;
    const overflows = tip.scrollHeight > tip.clientHeight;
    tip.setAttribute("role", overflows ? "region" : "tooltip");
    if (overflows) {
      tip.setAttribute("tabindex", "0");
      tip.setAttribute("aria-label", label);
    } else {
      tip.removeAttribute("tabindex");
      tip.removeAttribute("aria-label");
    }
    anchor.setAttribute(overflows ? "aria-details" : "aria-describedby", TERM_TIP_ID);
    anchor.removeAttribute(overflows ? "aria-describedby" : "aria-details");
  };

  /** マーカーの上に 6px 空けて下端を留める。上に収まらなければ下に出し、どちらにも収まらなければ広い側の余白（マーカーとの 6px と画面の端の 8px を除く）の高さに縮めて固定する */
  const place = (): void => {
    const rect = anchor.getBoundingClientRect();
    tip.style.height = "";
    tip.style.top = "auto";
    tip.style.bottom = "auto";
    const needed = tip.offsetHeight;
    const spaceAbove = rect.top - TIP_GAP - SCREEN_EDGE;
    const spaceBelow = innerHeight - rect.bottom - TIP_GAP - SCREEN_EDGE;
    const above = spaceAbove >= needed || (spaceBelow < needed && spaceAbove >= spaceBelow);
    const room = above ? spaceAbove : spaceBelow;
    // 収まらない: 縮めた高さで固定し、中身が変わっても大きさを変えない
    if (needed > room) tip.style.height = `${String(Math.max(room, 0))}px`;
    tip.style.left = `${String(Math.max(SCREEN_EDGE, Math.min(rect.left, innerWidth - tip.offsetWidth - SCREEN_EDGE)))}px`;
    if (above) tip.style.bottom = `${String(innerHeight - rect.top + TIP_GAP)}px`;
    else tip.style.top = `${String(rect.bottom + TIP_GAP)}px`;
    applyRole();
  };

  /** 押して残した状態で、ツールチップとマーカーの外を押したら閉じる */
  const closeOnOutsidePress = (event: Event): void => {
    const target = event.target;
    if (target instanceof Node && (tip.contains(target) || anchor.contains(target))) return;
    on.close();
  };

  // 開いたとき（と、開いた直後の描画の前）に配置先を決める。押して残した状態なら外側の押下も確認する
  tip.addEventListener("toggle", (event) => {
    if ((event).newState === "open") {
      place();
      if (pinned) document.addEventListener("pointerdown", closeOnOutsidePress, true);
    } else {
      document.removeEventListener("pointerdown", closeOnOutsidePress, true);
      stopWatchingFonts();
    }
  });
  requestAnimationFrame(() => {
    if (tip.matches(":popover-open")) place();
  });
  // 開いている間に書体が適用されるとマーカーの位置が動くので置き直し、閉じた後は監視を終える
  const stopWatchingFonts = watchFonts(() => {
    if (tip.matches(":popover-open")) place();
    else stopWatchingFonts();
  });

  // 中の項目のリンクは、その項目へ移る
  tip.addEventListener("click", (event) => {
    const link = (event.target as Element).closest<HTMLElement>("a.tt-link");
    if (link === null) return;
    event.preventDefault();
    on.open(link.getAttribute("data-id") ?? "");
  });

  tip.addEventListener("keydown", (event) => {
    // Esc: ツールチップだけを閉じてマーカーへフォーカスを戻す（全画面を閉じる Esc として受けさせない）
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      anchor.focus();
      on.close();
      return;
    }
    if (event.key !== "Tab") return;
    // 最初のリンクの Shift+Tab はマーカーへ、最後のリンクの次は本文のマーカーの次の要素へ移す（リンクが無ければツールチップ自身から移す）
    const links = focusablesIn(tip);
    const inside = links.length === 0 ? [tip] : links;
    const edge = event.shiftKey ? inside[0] : inside.at(-1);
    if (document.activeElement !== edge) return;
    event.preventDefault();
    if (event.shiftKey) {
      anchor.focus();
      return;
    }
    const after = focusablesIn(anchor.closest(".md") ?? document.body).filter((node) => !tip.contains(node));
    const next = after[after.indexOf(anchor) + 1] ?? anchor;
    next.focus();
    // マーカーへ戻るときは focusout で閉じないため、ここで閉じる
    if (next === anchor) on.close();
  });

  // 中からマーカーでもツールチップでもない所へフォーカスが出たら閉じる
  tip.addEventListener("focusout", (event) => {
    const to = event.relatedTarget;
    if (to instanceof Node && !tip.contains(to) && to !== anchor) on.close();
  });

  return { tip, place };
};

/** ツールチップを返却する。使用する側が文書に入れて `showPopover()` で開く。開くとマーカーの上に配置し、上に収まらなければ下に、どちらにも収まらなければ広い側の高さに縮める */
export const termTip = (props: TermTipProps): HTMLElement => createTip(props).tip;

/** 本文の見出しを、本文のスクロール領域の上端までスクロールする（名前の見出しが無ければ false）。埋め込んだ HTML の差分の、選んでいない見せ方にのみある見出しは、見せ方を変えずに範囲の差分の上端までスクロールする */
export const scrollToHeading = ({ root, slug }: { root: ParentNode; slug: string }): boolean => {
  // 畳んだセクションの中の見出しは、包む入れ物を開いてからスクロールする
  revealHeading({ root, slug });
  const headings = [...root.querySelectorAll(`[data-heading="${CSS.escape(slug)}"]`)];
  // 描画していない見出しは矩形を持たない
  const target = headings.find(isRendered) ?? headings.map((heading) => heading.closest(`.${RANGE_DIFF_CLASS}`)).find((range) => range !== null);
  if (target === undefined) return false;
  target.scrollIntoView({ block: "start" });
  return true;
};

/** 項目の ID のリンク（本文）とボタン（スレッドの書き込み） */
const ITEM_ID_SELECTOR = "a.idref, button.idlink";

/** 本文のマーカーのツールチップを隠すまで待つミリ秒（マーカーからツールチップへポインターを動かす間に削除しない） */
const TIP_HIDE_DELAY_MS = 150;

/** ツールチップを隠す待ちのタイマー */
let tipTimer = 0;

/** ツールチップを表示した契機。`hover` はポインター（押下で移ったフォーカスを含む）、`focus` はキーボードのフォーカス、`press` は押して残した */
type TipCause = "hover" | "focus" | "press";

/** 今出している（出していた）ツールチップのマーカーと、表示した契機 */
let tipState: { mark: HTMLElement; by: TipCause } | null = null;

/** Esc で閉じてマーカーへフォーカスを戻すとき、そのマーカーのフォーカスでツールチップを出し直さない */
let refocused: Element | null = null;

/** 今のツールチップの要素（出している間だけ文書にある） */
const currentTip = (): HTMLElement | null => {
  return document.getElementById(TERM_TIP_ID);
};

/** `root` の中のマーカー・リンク・ボタンが、ツールチップを開いているか */
export const hasOpenTip = (root: Element): boolean => {
  return currentTip() !== null && tipState !== null && root.contains(tipState.mark);
};

/** 押して残しているか。ツールチップがまだ文書にあって開いているときに限る（詳細パネルの描き直しで削除されたものは残していないとみなす） */
const isPinned = (): boolean => {
  return tipState?.by === "press" && currentTip()?.matches(":popover-open") === true;
};

/** ポインターの動きで閉じずに残すか。押して残しているか、キーボードのフォーカスで出していて、フォーカスがマーカーかツールチップの中にある */
const isKept = (): boolean => {
  if (isPinned()) return true;
  const tip = currentTip();
  if (tipState?.by !== "focus" || tip?.matches(":popover-open") !== true) return false;
  return tipState.mark.contains(document.activeElement) || tip.contains(document.activeElement);
};

/** フォーカスを受けた要素から、表示した契機を決める */
const focusCause = (target: EventTarget | null): "hover" | "focus" => (target instanceof Element && target.matches(":focus-visible") ? "focus" : "hover");

/** 出しているツールチップの契機を書き換える。押して残したものは変えない */
const setTipCause = (by: TipCause): void => {
  if (tipState !== null && tipState.by !== "press") tipState.by = by;
};

/** マーカーがツールチップを指す属性（リンクを持つツールチップと中身が収まらないツールチップは `aria-details`、tooltip の役割のものは `aria-describedby`） */
const TIP_REF_ATTRS = ["aria-describedby", "aria-details"] as const;

/** ツールチップを文書から除き、指していたマーカーの属性を解除する */
const removeTip = (): void => {
  const tip = currentTip();
  if (tip !== null) {
    if (tip.matches(":popover-open")) tip.hidePopover();
    tip.remove();
  }
  if (tipState !== null) for (const attr of TIP_REF_ATTRS) tipState.mark.removeAttribute(attr);
};

/** ツールチップを隠す（`now` が偽のときは、少し待ち、その時点で残す状態でなければ）。要素を文書から除き、マーカーの参照を解除する */
export const hideTermTip = (now: boolean): void => {
  window.clearTimeout(tipTimer);
  const hide = (): void => {
    removeTip();
    tipState = null;
  };
  if (now) hide();
  else {
    tipTimer = window.setTimeout(() => {
      if (!isKept()) hide();
    }, TIP_HIDE_DELAY_MS);
  }
};

/** マーカーの上に、一致した項目のツールチップを出す。重ねる面の上にも出せるよう、マーカーのある詳細パネル・全画面のモーダルの中に配置する（モーダルの外は操作できない） */
const showTermTip = ({
  mark,
  entries,
  by,
  onOpen,
}: {
  mark: HTMLElement;
  entries: TermTipEntry[];
  by: TipCause;
  onOpen: (id: string) => void;
}): void => {
  window.clearTimeout(tipTimer);
  const previous = currentTip();
  // 同じマーカーで出しているときは、押して残す場合を除いて出し直さず、契機のみを変える（中のスクロールを保つ）
  if (tipState?.mark === mark && previous?.matches(":popover-open") === true && (by !== "press" || tipState.by === "press")) {
    setTipCause(by);
    return;
  }
  removeTip();
  const { tip, place } = createTip({
    entries,
    anchor: mark,
    pinned: by === "press",
    on: {
      open: (id) => {
        hideTermTip(true);
        onOpen(id);
      },
      close: () => { hideTermTip(true); },
    },
  });
  // ツールチップに乗せている間は削除しない
  tip.addEventListener("mouseenter", () => { window.clearTimeout(tipTimer); });
  tip.addEventListener("mouseleave", () => { hideTermTip(false); });
  tip.addEventListener("focusin", (event) => { setTipCause(focusCause(event.target)); });
  // 余白を押してフォーカスの行き先が無いときは、ポインターが乗っていなければ隠す（ウインドウの切り替えでは、フォーカスの位置が残るため隠れない）
  tip.addEventListener("focusout", (event) => {
    if (event.relatedTarget !== null || !tip.matches(":popover-open")) return;
    if (!mark.matches(":hover") && !tip.matches(":hover")) hideTermTip(false);
  });
  (mark.closest("dialog, aside") ?? document.body).append(tip);
  tip.showPopover();
  // 種類ごとに並べるツールチップはリンクを持つため、常に aria-details で指す
  if (tip.classList.contains("is-multi")) mark.setAttribute("aria-details", TERM_TIP_ID);
  // toggle のイベントを待たずに、開いた時点から位置と役割を決める
  place();
  tipState = { mark, by };
};

/** Esc でツールチップを隠す。中にフォーカスがあればマーカーへ戻し、全画面の Esc（元の大きさに戻す）を発生させない */
document.addEventListener(
  "keydown",
  (event) => {
    const tip = currentTip();
    // 詳細パネルが出したツールチップだけを対象にする
    if (event.key !== "Escape" || tipState === null || tip?.matches(":popover-open") !== true) return;
    // ボタンのツールチップが Esc を受ける間は、そのツールチップのみを消させる（この処理が先に動く）
    if (document.querySelector('[data-tooltip-layer][data-escape="own"]') !== null) return;
    const back = tip.contains(document.activeElement) ? tipState.mark : null;
    event.preventDefault();
    event.stopPropagation();
    hideTermTip(true);
    refocused = back;
    back?.focus();
    refocused = null;
  },
  true,
);

/** ツールチップに出す項目とスレッドを検索する、今の索引とスレッドの検索 */
export type TermTipSources = {
  /** null の間は項目のツールチップを出さない */
  index: RecordIndex | null;
  /** null（配る書き出し）ではスレッドのツールチップを出さない */
  threads: LookupThread | null;
};

/** 本文のマーカーに乗せる・フォーカスするとツールチップを出し、ポインターかフォーカスが離れると隠す（本文の要素に委ねて付ける）。キーボードのフォーカスがある間は、ポインターの動きで隠さない。用語 2 件以上か、資料・調査にも一致したマーカーは、押すとツールチップを残し、Tab で中へ移れる。本文を描き直さない間に変わった値も出すため、索引とスレッドは出すたびに `latest` から参照する */
export const attachTermTips = ({ root, latest, onOpen }: { root: HTMLElement; latest: () => TermTipSources; onOpen: (id: string) => void }): void => {
  /** イベントの先のマーカーと、一致した項目（用語 → 資料 → 調査の順）。用語 2 件以上か、資料・調査を含むか */
  const markOf = (event: Event): { mark: HTMLElement; entries: TermTipEntry[]; multi: boolean } | null => {
    const { index, threads } = latest();
    // 項目の ID のリンク・ボタンは、その項目 1 件のタイトルと状態を出す
    const idMark = (event.target as Partial<Element>).closest?.<HTMLElement>(ITEM_ID_SELECTOR) ?? null;
    // スレッドの ID と書き込みの ID のリンク・ボタンは、そのスレッドのタイトルと状態を出す
    const threadId = idMark?.getAttribute("data-thread") ?? null;
    if (idMark !== null && threadId !== null) {
      const thread = threads?.(threadId) ?? null;
      return thread === null ? null : { mark: idMark, entries: [{ kind: "thread", id: threadId, title: thread.title, status: thread.status }], multi: false };
    }
    if (idMark !== null) {
      const found = index?.byId.get(idMark.getAttribute("data-id") ?? idMark.textContent);
      return found === undefined ? null : { mark: idMark, entries: [{ kind: "item", itemKind: found.kind, item: found.item }], multi: false };
    }
    const mark = (event.target as Partial<Element>).closest?.<HTMLElement>("a.term") ?? null;
    if (mark === null) return null;
    const ids = (mark.getAttribute("data-ids") ?? mark.getAttribute("data-id") ?? "").split(" ");
    const entries = ids.flatMap((id): TermTipEntry[] => {
      const found = index?.byId.get(id);
      return found === undefined ? [] : [{ kind: found.kind, item: found.item }];
    });
    return entries.length === 0 ? null : { mark, entries, multi: entries.length > 1 || entries.some((entry) => entry.kind === "item" || entry.kind === "thread" || !isDirectLink(entry.kind)) };
  };
  root.addEventListener("mouseover", (event) => {
    // 指で押したときの互換のイベントではツールチップを出さない（ID は 1 回の押下で移り、用語は押下で出す）
    if (isTouchInput()) return;
    const found = markOf(event);
    // 残している間は、ほかのマーカーに乗せても替えない
    if (found !== null && !isKept()) showTermTip({ ...found, by: "hover", onOpen });
  });
  root.addEventListener("focusin", (event) => {
    if (isTouchInput()) return;
    const found = markOf(event);
    if (found !== null && found.mark !== refocused && !isReturnedFocus(found.mark)) showTermTip({ ...found, by: focusCause(event.target), onOpen });
  });
  root.addEventListener("mouseout", (event) => {
    if (markOf(event) !== null) hideTermTip(false);
  });
  root.addEventListener("focusout", (event) => {
    const to = (event).relatedTarget;
    // ツールチップの中へ移るときは残す。フォーカスの行き先が無いときは、押して残している間（余白の押下）と、フォーカスの位置が残る間（ウインドウの切り替え）も残す
    if (markOf(event) === null || (to instanceof Node && currentTip()?.contains(to) === true)) return;
    if (to === null && isKept()) return;
    hideTermTip(true);
  });
  // Tab で、ツールチップの中の最初のリンクか、中身が収まらないツールチップへ移る
  root.addEventListener("keydown", (event) => {
    const found = markOf(event);
    const tip = currentTip();
    if (event.key !== "Tab" || event.shiftKey || found === null || tip?.matches(":popover-open") !== true) return;
    const first = found.multi ? tip.querySelector<HTMLElement>("a[href]") : tip.matches("[tabindex='0']") ? tip : null;
    if (first === null) return;
    event.preventDefault();
    first.focus();
  });
  // 指で押した用語 1 件だけのマーカーは、1 回目で押して残したツールチップを出し、出ている間の 2 回目で移る。マーカー自身の移動のリスナーより先に受ける
  root.addEventListener(
    "click",
    (event) => {
      const found = isTouchInput() ? markOf(event) : null;
      if (found === null || found.multi || !found.mark.matches("a.term")) return;
      if (tipState?.mark === found.mark && isPinned()) {
        hideTermTip(true);
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      showTermTip({ ...found, by: "press", onOpen });
    },
    true,
  );
  root.addEventListener("click", (event) => {
    const found = markOf(event);
    if (found === null) return;
    // 用語 2 件以上か、資料・調査にも一致したマーカーは、押すとツールチップを残す（移る先は中のリンクで選ぶ）
    if (found.multi) {
      showTermTip({ ...found, by: "press", onOpen });
      return;
    }
    // 用語 1 件だけに一致したマーカーを押して項目へ移るときは、ツールチップを残さない
    hideTermTip(true);
  });
};

/** コメントの一覧から開いたとき、そのコメントの箇所を含む最も内側のブロックにマーカーの色の背景を付け、描いた後にそのブロックまでスクロールする。範囲が決まらなければ示さない。戻り値は、示した箇所を元に戻す関数 */
export const applyHighlight = ({ root, loc }: { root: ParentNode; loc: Location }): (() => void) => {
  if (loc.kind === "body") {
    // HTML の本文: 枠の文書の body の中で示す
    const frame = root.querySelector<HTMLIFrameElement>(`iframe[${HTML_BODY_ATTR}]`);
    if (frame !== null) return highlightFrameQuote({ frame, loc });
  }
  const scopes =
    loc.kind === "value"
      ? [...root.querySelectorAll(`[${VALUE_KEY_ATTR}]`)].filter((element) => element.getAttribute(VALUE_KEY_ATTR) === loc.key)
      : [...root.querySelectorAll(".md")];
  for (const scope of scopes) {
    const range = findQuoteRange({ root: scope, loc });
    const block = range === null ? null : highlightBlockOf(range);
    if (block === null) continue;
    block.classList.add("loc-hit");
    // 文書に入れた後でないとスクロールできない
    const scroll = requestAnimationFrame(() => { block.scrollIntoView({ block: "center" }); });
    return () => {
      cancelAnimationFrame(scroll);
      block.classList.remove("loc-hit");
    };
  }
  return () => undefined;
};
