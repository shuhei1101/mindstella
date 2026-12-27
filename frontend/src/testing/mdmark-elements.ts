// mdmark の部品のカスタム要素の差し替え。React がプロパティとして代入できるように要素を登録し、ビューはカードを描いて押下を `mdmark-item-click` で送信する
import type { MdmarkComment, MdmarkViewBoardColumn, MdmarkMapOptions, MdmarkSelectionAction, MdmarkTableColumn, MdmarkTableRow, MdmarkViewItem } from "@/shared/adapters/mdmark-elements";

/** ビューのカードを、値を受け取った後の別のタスクで描くか（本物は読み込みを終えた後の描画で描く） */
export const fakeViewTiming = { delayed: false };

class FakeView extends HTMLElement {
  columns: string[] = [];
  group = "";
  order: string[] = [];
  columnEmptyText: Record<string, string> = {};
  viewSwitch = true;
  filterDrawer = true;
  stackMaxWidth = 0;
  dragScroll = false;
  fill = false;
  #selected: string | undefined = undefined;
  #items: MdmarkViewItem[] = [];
  #renderCard: ((item: MdmarkViewItem) => Node) | null = null;
  #cards = new Map<string, HTMLElement>();
  #timer = 0;
  #boardColumns: Record<string, MdmarkViewBoardColumn> | undefined = undefined;

  get boardColumns(): Record<string, MdmarkViewBoardColumn> | undefined {
    return this.#boardColumns;
  }

  set boardColumns(value: Record<string, MdmarkViewBoardColumn> | undefined) {
    this.#boardColumns = value;
    this.#draw();
  }

  get selected(): string | undefined {
    return this.#selected;
  }

  set selected(value: string | undefined) {
    this.#selected = value;
    // 選択のみの変更では、カードを描き直さずに選択中の表示を書き換える
    for (const [key, card] of this.#cards) this.#mark({ card, key });
  }

  get items(): MdmarkViewItem[] {
    return this.#items;
  }

  set items(value: MdmarkViewItem[]) {
    this.#items = value;
    this.#draw();
  }

  get renderCard(): ((item: MdmarkViewItem) => Node) | null {
    return this.#renderCard;
  }

  set renderCard(value: ((item: MdmarkViewItem) => Node) | null) {
    this.#renderCard = value;
    this.#draw();
  }

  /** 描き直す（`fakeViewTiming.delayed` の間は、続けて受け取った値をまとめて別のタスクで描く） */
  #draw(): void {
    window.clearTimeout(this.#timer);
    if (fakeViewTiming.delayed) this.#timer = window.setTimeout(() => { this.#paint(); }, 20);
    else this.#paint();
  }

  /** 選択中のカードに `aria-current` を付ける */
  #mark({ card, key }: { card: HTMLElement; key: string }): void {
    if (key === this.#selected) card.setAttribute("aria-current", "true");
    else card.removeAttribute("aria-current");
  }

  /** 列ごとに見出し（状態と件数）・カード・末尾の要素を並べ、押下で `mdmark-item-click` を送信する。末尾の要素の中のフォーカスは、描き直しの後も保つ */
  #paint(): void {
    const render = this.#renderCard;
    if (render === null) return;
    const focused = document.activeElement;
    const board = document.createElement("div");
    board.className = "mdmark-view-board";
    for (const value of this.order) {
      const items = this.#items.filter((item) => item.values[this.group] === value);
      const column = document.createElement("section");
      column.className = "mdmark-view-column";
      column.setAttribute("aria-label", value);
      const heading = document.createElement("h2");
      const count = document.createElement("span");
      count.className = "mdmark-view-column-count";
      count.textContent = String(this.#boardColumns?.[value]?.count ?? items.length);
      heading.append(`${value} `, count);
      column.append(heading);
      if (items.length === 0) column.append(this.columnEmptyText[value] ?? "");
      for (const item of items) column.append(this.#card({ item, render }));
      const footer = this.#boardColumns?.[value]?.footer;
      if (footer !== undefined) column.append(footer);
      board.append(column);
    }
    this.replaceChildren(board);
    const inFooter = Object.values(this.#boardColumns ?? {}).some(({ footer }) => footer.contains(focused));
    if (inFooter && focused instanceof HTMLElement) focused.focus();
  }

  /** 1 件のカード。押下で `mdmark-item-click` を送信する */
  #card({ item, render }: { item: MdmarkViewItem; render: (item: MdmarkViewItem) => Node }): HTMLElement {
    // 描き直しても同じ key のカードは同じ要素を使う
    let card = this.#cards.get(item.key);
    if (card === undefined) {
      card = document.createElement("div");
      card.className = "mdmark-view-card";
      card.dataset["key"] = item.key;
      card.tabIndex = 0;
      card.addEventListener("click", () => {
        this.dispatchEvent(new CustomEvent("mdmark-item-click", { detail: { key: item.key } }));
      });
      // ↑・↓ は同じ列の前後のカードへフォーカスを移す
      card.addEventListener("keydown", (event) => {
        if (event.target !== card || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
        event.preventDefault();
        const next = event.key === "ArrowDown" ? card.nextElementSibling : card.previousElementSibling;
        if (next instanceof HTMLElement && next.classList.contains("mdmark-view-card")) next.focus();
      });
      this.#cards.set(item.key, card);
    }
    card.replaceChildren(render(item));
    this.#mark({ card, key: item.key });
    return card;
  }
}

class FakeComments extends HTMLElement {
  comments: MdmarkComment[] = [];
  externalForm = false;
  matchIgnore = "";
  selectionActions: MdmarkSelectionAction[] = [];
}

class FakeMap extends HTMLElement {
  source = "";
  options: Partial<MdmarkMapOptions> = {};
}

/** `<mdmark-table>` が受け付ける機能（mdmark の `TABLE_ELEMENT_FEATURES`） */
const TABLE_ELEMENT_FEATURES = new Set(["sort", "pin", "filter", "resize", "count", "columns", "reorder", "add", "rowpress"]);

class FakeTable extends HTMLElement {
  #features: Record<string, { enabled: false }> = {};
  #columns: MdmarkTableColumn[] = [];
  #rows: MdmarkTableRow[] = [];

  get columns(): MdmarkTableColumn[] {
    return this.#columns;
  }

  set columns(value: MdmarkTableColumn[]) {
    this.#columns = value;
    this.#draw();
  }

  get features(): Record<string, { enabled: false }> {
    return this.#features;
  }

  set features(value: Record<string, { enabled: false }>) {
    this.#features = value;
    this.#draw();
  }

  get rows(): MdmarkTableRow[] {
    return this.#rows;
  }

  set rows(value: MdmarkTableRow[]) {
    this.#rows = value;
    this.#draw();
  }

  /** 行ごとにセルを描く（`render` があればその要素、無ければ値の文字）。受け付けない機能があれば mdmark と同じく表を描かずに誤りを出す */
  #draw(): void {
    const unknown = Object.keys(this.#features).find((name) => !TABLE_ELEMENT_FEATURES.has(name));
    if (unknown !== undefined) {
      this.replaceChildren(`この表を表示できません: features.${unknown} は受け付けない機能です。`);
      return;
    }
    const table = document.createElement("table");
    for (const row of this.#rows) {
      const tr = document.createElement("tr");
      for (const column of this.#columns) {
        const td = document.createElement("td");
        const value = row.values[column.key] ?? null;
        if (column.render === undefined) td.textContent = value ?? "";
        else td.append(column.render(value, row));
        tr.append(td);
      }
      table.append(tr);
    }
    this.replaceChildren(table);
  }
}

/** 差し替えの要素を登録する（登録済みなら何もしない） */
export const defineFakeMdmarkElements = (): void => {
  const entries: [string, CustomElementConstructor][] = [
    ["mdmark-view", FakeView],
    ["mdmark-comments", FakeComments],
    ["mdmark-map", FakeMap],
    ["mdmark-table", FakeTable],
  ];
  for (const [name, element] of entries) {
    if (customElements.get(name) === undefined) customElements.define(name, element);
  }
};
