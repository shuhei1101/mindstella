// 描いた Markdown の本文の見せ方。mdmark が描いた React の外部の DOM に手を入れる。表は mdmark の表の機能のまま描き、見せ方を適用しない
import { EMBEDDED_HTML_CLASS, HEADING_SELECTOR } from "@/shared/core/body-links";
import { h, markupIcon, type MarkupIconName } from "@/shared/core/dom-parts";

/** 本文のセクションの見せ方（表示の設定の切り替え） */
export type BodyView = {
  /** セクションの折りたたみ */
  fold: boolean;
};

/** 本文の見せ方の項目（表示の設定に並べる順） */
export const BODY_VIEW_KEYS: readonly (keyof BodyView)[] = ["fold"];

/** 表示の設定のチェックボックスと「この端末で変えている項目」に出す名前 */
export const BODY_VIEW_LABELS: Record<keyof BodyView, string> = {
  fold: "セクションの折りたたみ",
};

/** 個人の上書きが無いときの本文の見せ方（折りたたみはオン） */
export const BODY_VIEW_DEFAULT: BodyView = { fold: true };

/** `section` マーカーで閉じる指定の見出しが持つ属性。値は `false` のみで、ほかの見出しは持たない */
export const SECTION_OPEN_ATTR = "data-section-open";

/** 差分の表示で、変更を含むセクションを開く判定に使用するセレクタ（mdmark の差分のブロックと、埋め込んだ HTML の範囲の変更のマーカー） */
export const CHANGED_BLOCK_SELECTOR = ".mdmark-diff-block, [data-df]";

/** 見出し 1 つの、利用者が変えた開閉 */
export type SectionState = {
  /** 開いているか */
  open: boolean;
  /** 記録した時点の `section` マーカーの指定（指定なしは `open`） */
  marker: "open" | "closed";
};

/** 本文 1 つの開閉の記録を読み書きする関数の組 */
export type SectionMemory = {
  /** 見出しの名前ごとの記録を返却する */
  read: () => Record<string, SectionState>;
  /** 見出し 1 つの記録を書き込む */
  write: (entry: { heading: string; state: SectionState }) => void;
};

/** 本文で使用している見出しの階層のうち、上からこの数の階層にだけ開閉を配置する */
const FOLD_LEVELS = 2;

/** mdmark が描いた Alert の囲みの種類（クラス `markdown-alert-{種類}`）→ 見出しの頭に配置するアイコン */
const CALLOUT_KINDS: Record<string, MarkupIconName> = {
  note: "info",
  tip: "star",
  important: "flag",
  warning: "alert",
  caution: "alert",
};

/** セクションの中身の入れ物の class（畳むと `hidden="until-found"` にする） */
const SECTION_BODY_CLASS = "md-section-body";

/** 取り込み先の本文の入れ物のセレクタ */
const INCLUDE_SELECTOR = ".mdmark-include";

/** mdmark の表の行の詳細のセレクタ（閉じている間は `hidden` を持つ） */
const ROW_DETAIL_SELECTOR = "tr.mdmark-row-detail";

/** 見出しの階層の数 */
const HEADING_LEVELS = [1, 2, 3, 4, 5, 6] as const;

/** 見出しごとの、開閉を変えて記録に書き込む関数（`revealHeading` が使用する） */
const sectionToggles = new WeakMap<HTMLElement, (folded: boolean) => void>();

/** セクションの中身の入れ物に振る id の通し番号 */
let sectionSeq = 0;

/** 見出しの階層（元の Markdown の階層。無ければ要素の階層） */
const headingLevel = (element: HTMLElement): number => {
  return Number(element.dataset["mdLevel"] ?? element.tagName.slice(1));
};

/** 見出しの要素か */
const isHeading = (element: Element): element is HTMLElement => {
  return /^H[1-6]$/.test(element.tagName);
};

/** 見出しのセクションの中身（次の同じか上の階層の見出しまで）を入れ物で包んで返却する。中身が無ければ null */
const wrapSection = (heading: HTMLElement): HTMLElement | null => {
  const level = headingLevel(heading);
  const items: Element[] = [];
  for (
    let node = heading.nextElementSibling;
    node !== null && !(isHeading(node) && headingLevel(node) <= level);
    node = node.nextElementSibling
  ) {
    items.push(node);
  }
  if (items.length === 0) return null;
  const body = h({ tag: "div", attrs: { class: SECTION_BODY_CLASS, id: `md-section-${String((sectionSeq += 1))}` } });
  heading.after(body);
  body.append(...items);
  return body;
};

/** 見出しと中身の開閉の属性を設定する。畳んだ中身は `hidden="until-found"` にし、ページ内の検索の対象に残す */
const setFolded = ({ heading, folded }: { heading: HTMLElement; folded: boolean }): void => {
  const body = heading.nextElementSibling;
  if (body === null || !body.classList.contains(SECTION_BODY_CLASS)) return;
  heading.dataset["folded"] = String(folded);
  heading.querySelector(".md-fold")?.setAttribute("aria-expanded", String(!folded));
  if (folded) body.setAttribute("hidden", "until-found");
  else body.removeAttribute("hidden");
};

/** 本文の見出しの文言（# のリンクと開閉のボタンを除く） */
const headingLabel = (heading: HTMLElement): string => {
  return [...heading.childNodes]
    .filter((node) => !(node instanceof HTMLElement && node.matches(".h-link, .md-fold")))
    .map((node) => node.textContent ?? "")
    .join("")
    .trim();
};

/** 要素が、埋め込んだ HTML の範囲（`.mdmark-html`）の中にあるか（範囲の中の要素には、Alert の見せ方を適用しない） */
const inEmbeddedHtml = (element: Element): boolean => {
  return element.closest(`.${EMBEDDED_HTML_CLASS}`) !== null;
};

/** 見出し 1 つのセクションの中身を包んで開閉のボタンを配置し、開いた直後の開閉を決める（中身が無ければ何もしない） */
const addFoldButton = ({ heading, stored, memory }: { heading: HTMLElement; stored: Record<string, SectionState>; memory: SectionMemory | undefined }): void => {
  const body = wrapSection(heading);
  if (body === null) return;
  const name = heading.dataset["heading"] ?? headingLabel(heading);
  const marker = heading.getAttribute(SECTION_OPEN_ATTR) === "false" ? "closed" : "open";
  const label = `${headingLabel(heading)}を開閉`;
  /** 開閉を変えて記録に書き込む */
  const toggle = (folded: boolean): void => {
    setFolded({ heading, folded });
    // 本文の高さが変わったので、表の見出しの固定の位置を修正する（描いた直後の開閉では、見出しの数だけレイアウトを計算し直すため送信しない）
    heading.closest(".panel-body")?.dispatchEvent(new Event("scroll"));
    memory?.write({ heading: name, state: { open: !folded, marker } });
  };
  sectionToggles.set(heading, toggle);
  heading.prepend(
    h({
      tag: "button",
      attrs: {
        class: "md-fold",
        type: "button",
        "aria-expanded": "true",
        "aria-controls": body.id,
        "aria-label": label,
        "data-tooltip": label,
        onclick: () => { toggle(heading.dataset["folded"] !== "true"); },
      },
      children: [markupIcon("chev")],
    }),
  );
  // ページ内の検索・リンクで畳んだ中身に該当した: ブラウザが開く前に、見出しの開閉の状態を開いたにそろえる
  body.addEventListener("beforematch", () => { toggle(false); });
  // 変更を含むセクションは開き、記録の指定が今と同じなら記録の開閉、それ以外はマーカーの指定にする
  const record = Object.hasOwn(stored, name) ? stored[name] : undefined;
  const open = body.querySelector(CHANGED_BLOCK_SELECTOR) !== null || (record?.marker === marker ? record.open : marker === "open");
  setFolded({ heading, folded: !open });
};

/** 入れ物の直下の見出しのうち `isTarget` に該当するものへ、開閉のボタンを配置する */
const foldSections = ({ container, isTarget, ...rest }: { container: HTMLElement; isTarget: (heading: HTMLElement) => boolean; stored: Record<string, SectionState>; memory: SectionMemory | undefined }): void => {
  // 上の階層から包む（下の階層の見出しは、上の階層の入れ物の中で包む）
  for (const level of HEADING_LEVELS) {
    for (const heading of container.querySelectorAll<HTMLElement>(HEADING_SELECTOR)) {
      // その階層の見出しのうち、入れ物の直下か上の階層の中身の直下にあるものだけ
      const parent = heading.parentElement;
      if (headingLevel(heading) !== level || (parent !== container && parent?.classList.contains(SECTION_BODY_CLASS) !== true)) continue;
      if (isTarget(heading)) addFoldButton({ heading, ...rest });
    }
  }
};

/** 本文の見出しに開閉の矢印のボタンを配置する（上位の `FOLD_LEVELS` 階層と、閉じる指定の見出し。取り込み先の中は閉じる指定の見出しだけ） */
const addFoldButtons = ({ root, memory }: { root: HTMLElement; memory: SectionMemory | undefined }): void => {
  if (root.querySelector(".md-fold") !== null) return;
  const stored = memory?.read() ?? {};
  const levels = new Set([...new Set([...root.children].filter(isHeading).map(headingLevel))].sort((a, b) => a - b).slice(0, FOLD_LEVELS));
  const isClosed = (heading: HTMLElement): boolean => heading.getAttribute(SECTION_OPEN_ATTR) === "false";
  foldSections({ container: root, isTarget: (heading) => levels.has(headingLevel(heading)) || isClosed(heading), stored, memory });
  // 取り込み先は外側から順に、それぞれの中でセクションを閉じる
  for (const container of root.querySelectorAll<HTMLElement>(INCLUDE_SELECTOR)) {
    if (!inEmbeddedHtml(container)) foldSections({ container, isTarget: isClosed, stored, memory });
  }
};

/** 要素を包む、mdmark の表の閉じた行の詳細を全て開く（mdmark が行の先頭のセルに配置した開閉のボタンを押し、`aria-expanded` と見出し行の位置を合わせさせる） */
const openRowDetails = ({ root, target }: { root: ParentNode; target: HTMLElement }): void => {
  for (let row = target.closest(ROW_DETAIL_SELECTOR); row !== null; row = row.parentElement?.closest(ROW_DETAIL_SELECTOR) ?? null) {
    if (row.hasAttribute("hidden")) root.querySelector<HTMLElement>(`button[aria-controls="${CSS.escape(row.id)}"]`)?.click();
  }
};

/** 本文の中の見出しへ移る前に、その見出しと、見出しを包む畳んだ入れ物（セクションと表の行の詳細）を全て開く（開閉の矢印の `aria-expanded` も合わせる） */
export const revealHeading = ({ root, slug }: { root: ParentNode; slug: string }): void => {
  for (const target of root.querySelectorAll<HTMLElement>(`[data-heading="${CSS.escape(slug)}"]`)) {
    openRowDetails({ root, target });
    const headings: (Element | null)[] = [target];
    for (
      let body = target.closest<HTMLElement>(`.${SECTION_BODY_CLASS}`);
      body !== null;
      body = body.parentElement?.closest<HTMLElement>(`.${SECTION_BODY_CLASS}`) ?? null
    ) {
      headings.push(body.previousElementSibling);
    }
    for (const heading of headings) {
      if (heading instanceof HTMLElement && heading.dataset["folded"] === "true") sectionToggles.get(heading)?.(false);
    }
  }
};

/** mdmark が描いた Alert の囲み（`div.markdown-alert`）の見出し（`p.markdown-alert-title`）の頭に、種類のアイコンを配置する（配置してあれば重ねない） */
const decorateCallouts = (root: HTMLElement): void => {
  for (const callout of root.querySelectorAll<HTMLElement>("div.markdown-alert")) {
    if (inEmbeddedHtml(callout)) continue;
    const title = callout.querySelector<HTMLElement>(":scope > p.markdown-alert-title");
    const kind = [...callout.classList].find((name) => name.startsWith("markdown-alert-") && name !== "markdown-alert-title")?.slice("markdown-alert-".length);
    const name = kind === undefined ? undefined : CALLOUT_KINDS[kind];
    if (title === null || name === undefined || title.firstElementChild?.matches("svg.icon") === true) continue;
    title.prepend(markupIcon(name));
  }
};

/** 描いた本文に見せ方を適用する。`display` は表示の設定の値、`fold` は開閉を配置できる本文か（「原文の差分」では偽にする）、`memory` は変えた開閉の読み書き（省くと保存せず、マーカーの指定の開閉で描く）。表は `renderMarkdown` の `table` で mdmark の表の機能のまま描き、ここでは適用しない */
export const decorateMarkdown = ({
  root,
  display = BODY_VIEW_DEFAULT,
  fold = true,
  memory,
}: {
  root: HTMLElement;
  display?: BodyView;
  fold?: boolean;
  memory?: SectionMemory;
}): void => {
  // 右側の目次をオンにすると、mdmark は本文を `.mdmark-content` に入れて目次と並べる
  if (fold && display.fold) addFoldButtons({ root: root.querySelector<HTMLElement>(":scope > .mdmark-content") ?? root, memory });
  decorateCallouts(root);
};
