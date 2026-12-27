// 状態ごとの列にカードを並べたボードと、項目のカード
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type RefCallback } from "react";
import { createPortal } from "react-dom";

import { useLibrary, useLibraryWait } from "@/shared/adapters/libraries";
import type { MdmarkViewItem } from "@/shared/adapters/mdmark-elements";

import { LibraryLoading } from "@/shared/components/library-loading";
import { ChoiceMark } from "@/shared/components/choice-mark";
import { CommentMark } from "@/shared/components/comment-mark";
import { DiffMark, type DiffMarks } from "@/shared/components/diff-mark";
import { FavoriteToggle } from "@/shared/components/favorite-toggle";
import { ItemDates } from "@/shared/components/item-dates";
import { ListPager } from "@/shared/components/list-pager";
import { PendingMark } from "@/shared/components/pending-mark";
import { RecordText } from "@/shared/components/record-text";
import { sortItems } from "@/shared/components/card-sort";
import { addedTitle } from "@/shared/components/table";
import { TagList } from "@/shared/components/tag-list";
import type { PendingMarkKind, ScreenEdit } from "@/shared/core/edits";
import { pageOf, pagesHaving, type PageTurn } from "@/shared/core/paging";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { compareIds, titleOf, type Item, type RecordIndex } from "@/shared/core/records";
import { useLatest } from "@/shared/hooks/use-latest";
import { useListOrderStore } from "@/shared/stores/list-order-store";

import classes from "./board.module.css";

/** ボードの 1 列 */
type BoardColumn = { status: string; items: Item[]; excluded: boolean };

/** 状態の並びの順に、状態ごとの項目を返却する（0 件の列も返却する） */
export const boardColumns = ({ items, statuses, statusFilter = [] }: { items: readonly Item[]; statuses: readonly string[]; statusFilter?: readonly string[] }): BoardColumn[] =>
  statuses.map((status) => ({
    status,
    items: items.filter((item) => item.status === status).sort((a, b) => compareIds(a.id, b.id)),
    excluded: statusFilter.length > 0 && !statusFilter.includes(status),
  }));

/** 状態の列ごとのページ */
export type BoardPaging = {
  /** 状態の列の今のページ */
  pageOf: (status: string) => number;
  onChange: (turn: PageTurn) => void;
  /** 差分の表示の間、変更のある項目の ID */
  changed: ReadonlySet<string>;
};

/** ボードの列の先頭に配置する保存待ちの追加の項目と、そのマーカー */
type AddedRow = { item: Item; mark: PendingMarkKind };

type BoardProps = {
  columns: BoardColumn[];
  /** カードの中身を描く。`order` はそのカードの列の、全てのページの並びの ID */
  card: (input: { item: Item; order: string[] }) => ReactNode;
  /** 列の中の並び（`sortRows` の `sort`）。無ければ引き渡した列の順 */
  sort?: string;
  emptyText: string;
  /** 状態の列の先頭に配置する保存待ちの追加の項目 */
  added?: (status: string) => AddedRow[];
  /** 詳細パネルで開いている項目の ID */
  selectedId?: string | null | undefined;
  /** カードを押した。`order` はそのカードの列の、全てのページの並びの ID */
  onOpen: (input: { id: string; order: string[] }) => void;
  /** 保存待ちの追加のカードを押した（保存待ちの編集の ID） */
  onOpenAdded: (id: string) => void;
  /** ボードのスクロール領域に付ける ref（スクロール位置の復元） */
  scrollRef?: RefCallback<HTMLElement>;
  /** 状態の列ごとのページ（省くと 1 ページ目のみを描く） */
  paging?: BoardPaging;
};

/** ボードの列の名前（`<mdmark-view>` の `columns`・`group`） */
const STATUS_COLUMN = "状態";

/** 保存待ちの追加の項目の `key` の頭 */
const ADDED_KEY_PREFIX = "add:";

/** カードの中で押下をカードへ伝えない操作の要素 */
const CARD_CONTROL_SELECTOR = "button, a, input, select, textarea";

/** 状態の条件で除外した列に出す文言 */
const EXCLUDED_TEXT = "状態の条件で外しています。";

/** 列を縦の 1 列に並べる要素の幅（px） */
const STACK_MAX_WIDTH = 720;

/** `<mdmark-view>` の列（まとめる列のみ） */
const GROUP_COLUMNS = [STATUS_COLUMN];

/** 中身の文字列が同じ間は、前と同じ参照を返却する */
const useSameWhileEqual = <T,>(value: T): T => {
  const text = JSON.stringify(value);
  return useMemo(() => JSON.parse(text) as T, [text]);
};

const FIRST_PAGES: BoardPaging = { pageOf: () => 1, onChange: () => undefined, changed: new Set() };

/** 列の先頭を、ボードのスクロール領域の上端に合わせる（狭い幅では、全ての列が 1 つのスクロール領域に縦に並ぶ） */
const revealColumn = (host: HTMLElement): void => {
  const column = host.closest(".mdmark-view-column");
  const board = host.closest(".mdmark-view-board");
  if (column === null || board === null) return;
  board.scrollTo({ top: board.scrollTop + column.getBoundingClientRect().top - board.getBoundingClientRect().top });
};

type ColumnFootersOptions = {
  view: { current: HTMLElement | null };
  hosts: Map<string, HTMLDivElement>;
  /** 列の並びの順の、状態と、全てのページの件数に保存待ちの追加の件数を加えた件数 */
  columns: readonly { status: string; total: number }[];
  ready: boolean;
};

/** `<mdmark-view>` が描いた列の末尾へ、ページの切り替えを描く要素を配置し、見出しの件数を全てのページの件数にする */
const useColumnFooters = ({ view, hosts, columns, ready }: ColumnFootersOptions): void => {
  const signature = JSON.stringify(columns);
  useEffect(() => {
    const root = view.current;
    if (root === null || !ready) return undefined;
    const entries = JSON.parse(signature) as { status: string; total: number }[];
    const place = (): void => {
      for (const [at, column] of [...root.querySelectorAll(".mdmark-view-column")].entries()) {
        const entry = entries[at];
        const host = entry === undefined ? undefined : hosts.get(entry.status);
        if (entry === undefined || host === undefined) continue;
        if (column.lastElementChild !== host) column.append(host);
        const count = column.querySelector(".mdmark-view-column-count");
        const text = entry.total.toLocaleString("ja-JP");
        if (count !== null && count.textContent !== text) count.textContent = text;
      }
    };
    place();
    const observer = new MutationObserver(place);
    observer.observe(root, { childList: true, subtree: true });
    return () => { observer.disconnect(); };
  }, [view, hosts, signature, ready]);
};

/** 列のページが変わったら、描き直しの後にその列の先頭を表示する。返却する関数をページの切り替えで呼ぶと、押したボタンのフォーカスも戻す */
const useColumnTop = ({ hosts, pages }: { hosts: Map<string, HTMLDivElement>; pages: readonly { status: string; page: number }[] }): ((host: HTMLElement) => void) => {
  const drawn = useRef<readonly { status: string; page: number }[] | null>(null);
  const pressed = useRef<{ host: HTMLElement; button: Element | null } | null>(null);
  const signature = JSON.stringify(pages);
  useEffect(() => {
    const before = drawn.current;
    const now = JSON.parse(signature) as { status: string; page: number }[];
    drawn.current = now;
    const turned = before === null ? undefined : now.find(({ status, page }) => (before.find((entry) => entry.status === status)?.page ?? page) !== page);
    if (turned === undefined) return undefined;
    // 項目への移動は、その項目までスクロールする
    const locating = useListOrderStore.getState().locating !== null;
    // `<mdmark-view>` の描き直しと、ルーターがスクロール位置を戻した後の描画で移す
    const frame = requestAnimationFrame(() => {
      const top = hosts.get(turned.status);
      if (!locating && top !== undefined) revealColumn(top);
      const press = pressed.current;
      pressed.current = null;
      if (press === null) return;
      // 押した番号が省かれたときは、今のページの番号へ移す
      const target = press.button?.isConnected === true ? press.button : press.host.querySelector('[aria-current="page"]');
      if (target instanceof HTMLElement) target.focus({ preventScroll: true });
    });
    return () => { cancelAnimationFrame(frame); };
  }, [hosts, signature]);
  return (host) => {
    pressed.current = { host, button: host.contains(document.activeElement) ? document.activeElement : null };
  };
};

/** 状態の列ごとに、ページの切り替えを描く要素を作る */
const footerHosts = (statuses: readonly string[]): Map<string, HTMLDivElement> =>
  new Map(statuses.map((status) => {
    const host = document.createElement("div");
    host.className = classes.columnFooter;
    return [status, host];
  }));

/** `<mdmark-view>` の 1 項目と、その中身 */
type Entry = { key: string; status: string; node: ReactNode };

export const Board = ({ columns, card, sort, emptyText, added, selectedId, onOpen, onOpenAdded, scrollRef, paging = FIRST_PAGES }: BoardProps) => {
  const { status } = useLibrary("mdmark");
  const waitingSince = useLibraryWait(["mdmark"]);
  const view = useRef<HTMLElement>(null);
  // 項目の key ごとの、カードの中身を描く要素（描き直しても同じ要素を mdmark へ返却する）
  const [hosts] = useState(() => new Map<string, HTMLDivElement>());
  const [footers] = useState(() => footerHosts(columns.map((column) => column.status)));
  // 状態の列ごとの、全てのページの並びと今のページ
  const pagers: { status: string; order: string[]; page: number; addedCount: number }[] = [];
  // 項目の key ごとの、その列の全てのページの並びの ID
  const orders = new Map<string, string[]>();
  const entries: Entry[] = [];
  for (const { status: columnStatus, items: columnItems, excluded } of columns) {
    if (excluded) {
      pagers.push({ status: columnStatus, order: [], page: 1, addedCount: 0 });
      continue;
    }
    const addedRows = added?.(columnStatus) ?? [];
    for (const { item, mark } of addedRows) {
      entries.push({ key: `${ADDED_KEY_PREFIX}${item.id}`, status: columnStatus, node: <AddedCard item={item} mark={mark} /> });
    }
    const items = sort === undefined ? columnItems : sortItems({ items: columnItems, sort });
    const order = items.map((item) => item.id);
    const paged = pageOf({ items, page: paging.pageOf(columnStatus) });
    pagers.push({ status: columnStatus, order, page: paged.page, addedCount: addedRows.length });
    for (const item of paged.items) {
      orders.set(item.id, order);
      entries.push({ key: item.id, status: columnStatus, node: card({ item, order }) });
    }
  }
  const hostOf = useCallback((key: string): HTMLDivElement => {
    let host = hosts.get(key);
    if (host === undefined) {
      host = document.createElement("div");
      // カードの中のボタン（星・タグ）の押下は `<mdmark-view>` のカードへ伝えない（項目を開かない）
      host.addEventListener("click", (event) => {
        if (event.target instanceof Element && event.target.closest(CARD_CONTROL_SELECTOR) !== null) event.stopPropagation();
      });
      hosts.set(key, host);
    }
    return host;
  }, [hosts]);
  const renderCard = useCallback((item: MdmarkViewItem): Node => hostOf(item.key), [hostOf]);
  // 押下を受けた時点の並びと受け取りで開く
  const latestRef = useLatest({ orders, onOpen, onOpenAdded });
  const onItemClick = useCallback((event: CustomEvent<{ key: string }>): void => {
    const { key } = event.detail;
    if (key.startsWith(ADDED_KEY_PREFIX)) {
      latestRef.current.onOpenAdded(key.slice(ADDED_KEY_PREFIX.length));
      return;
    }
    latestRef.current.onOpen({ id: key, order: latestRef.current.orders.get(key) ?? [key] });
  }, [latestRef]);
  // スクロール領域は `<mdmark-view>` が描いた中にあるため、描かれてから ref を付ける
  useEffect(() => {
    const root = view.current;
    if (root === null || scrollRef === undefined) return undefined;
    let attached: HTMLElement | null = null;
    const attach = (): void => {
      const board = root.querySelector<HTMLElement>(".mdmark-view-board");
      if (board === attached) return;
      attached = board;
      scrollRef(board);
    };
    attach();
    const observer = new MutationObserver(attach);
    observer.observe(root, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      scrollRef(null);
    };
  }, [status, scrollRef]);
  useColumnFooters({ view, hosts: footers, columns: pagers.map((pager) => ({ status: pager.status, total: pager.order.length + pager.addedCount })), ready: status === "ready" && waitingSince === null });
  const keepFocus = useColumnTop({ hosts: footers, pages: pagers.map((pager) => ({ status: pager.status, page: pager.page })) });
  // `selected` 以外を代入するとカードを描き直してフォーカスが失われるため、中身が同じ間は同じ参照を指定する
  const order = useSameWhileEqual(columns.map((column) => column.status));
  const items = useSameWhileEqual(entries.map(({ key, status: entryStatus }) => ({ key, values: { [STATUS_COLUMN]: entryStatus } })));
  const columnEmptyText = useSameWhileEqual(Object.fromEntries(columns.map(({ status: columnStatus, excluded }) => [columnStatus, excluded ? EXCLUDED_TEXT : emptyText])));
  if (status === "failed") {
    return <p className={classes.unavailable}>mdmark を読み込めないため、ボードを表示できません。ネットワークにつながっているか確認して、再読み込みしてください。</p>;
  }
  if (waitingSince !== null) {
    return (
      <div className={classes.loading}>
        <LibraryLoading startedAt={waitingSince} target="ボード" />
      </div>
    );
  }
  return (
    <>
      <mdmark-view
        ref={view}
        className={classes.view}
        columns={GROUP_COLUMNS}
        group={STATUS_COLUMN}
        order={order}
        columnEmptyText={columnEmptyText}
        viewSwitch={false}
        filterDrawer={false}
        stackMaxWidth={STACK_MAX_WIDTH}
        dragScroll
        fill
        items={items}
        renderCard={renderCard}
        selected={selectedId ?? undefined}
        onmdmark-item-click={onItemClick}
      />
      {entries.map(({ key, node }) => createPortal(node, hostOf(key), key))}
      {pagers.map(({ status: columnStatus, order: ids, page }) => {
        const host = footers.get(columnStatus);
        return host === undefined ? null : createPortal(<ListPager compact label={`${columnStatus}の列`} total={ids.length} page={page} changedPages={pagesHaving({ order: ids, ids: paging.changed })} onChange={(next) => {
          keepFocus(host);
          paging.onChange({ status: columnStatus, page: next });
        }} />, host, columnStatus);
      })}
    </>
  );
};

type AddedCardProps = { item: Item; mark: PendingMarkKind; onOpen?: (id: string) => void };

/** 追加する項目のカード。ID の場所に「ID は保存時に決定」を配置する。`onOpen` を引き渡すと破線の枠線のボタン、無ければ（ボードの中）中身だけ */
export const AddedCard = ({ item, mark, onOpen }: AddedCardProps) => {
  const content = (
    <>
      <span className={classes.addedTitle}>{addedTitle(item.title)}</span>
      <span className={classes.meta}>
        <span>ID は保存時に決定</span>
        <PendingMark kind={mark} />
      </span>
    </>
  );
  if (onOpen === undefined) return <div data-new-id={item.id} className={classes.added}>{content}</div>;
  return (
    <button type="button" data-new-id={item.id} className={classes.addedButton} onClick={() => { onOpen(item.id); }}>
      {content}
    </button>
  );
};

/** 追加する項目が属する列（状態が並びに無ければ最初の列）の保存待ちの追加の項目を返却する関数を作る */
export const addedCards = ({ edit, statuses }: { edit: ScreenEdit | null; statuses: readonly string[] }) => (status: string): AddedRow[] =>
  (edit?.adds ?? [])
    .filter((item) => (statuses.includes(item.status ?? "") ? item.status : statuses[0]) === status)
    .map((item) => ({ item, mark: edit?.marks[item.id] ?? "pending" }));

type ItemCardProps = {
  index: RecordIndex;
  /** タイトルと関係する項目のタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  item: Item;
  meta: (string | undefined)[];
  links: readonly string[];
  marks: DiffMarks | undefined;
  comments: Record<string, number>;
  /** 利用者が案を選んだ検討事項の ID。含む項目に案の選択のマーカーを出す */
  chosen?: ReadonlySet<string>;
  edit: ScreenEdit | null;
  /** 引き渡すとタグを並べ、押したタグを絞り込みに加える */
  onSelectTag?: (name: string) => void;
  /** 引き渡すとカードの右上に星を配置し、押すとお気に入りに登録・解除する */
  favorite?: { on: boolean; onToggle: () => void; disabled?: boolean };
};

export const ItemCard = ({ index, lookup, item, meta, links, marks, comments, chosen, edit, onSelectTag, favorite }: ItemCardProps) => {
  const mark = marks?.[item.id];
  const pending = edit?.marks[item.id];
  const count = comments[item.id] ?? 0;
  // タイトルの aria-describedby が指す、タイトルと関係する項目のタイトルの中の ID の説明
  const titleIdsId = `card-ids-${item.id}`;
  const linkIdsId = (id: string): string => `card-ids-${item.id}-${id}`;
  return (
    // 枠・選択中の表示・押下は `<mdmark-view>` のカードが持つ
    <div data-card={item.id} data-removing={pending === "remove" || undefined} data-starred={favorite !== undefined || undefined} className={classes.card}>
      {favorite === undefined ? null : (
        <span className={classes.favorite}>
          <FavoriteToggle title={item.title} on={favorite.on} onToggle={favorite.onToggle} disabled={favorite.disabled ?? false} />
        </span>
      )}
      <span data-id={item.id} aria-describedby={[titleIdsId, ...links.map(linkIdsId)].join(" ")} className={classes.title}>
        <RecordText text={item.title} mode="marker" lookup={lookup} descriptionId={titleIdsId} />
      </span>
      <span className={classes.meta}>
        {mark === undefined ? null : <DiffMark kind={mark} />}
        <span className={classes.id}>{item.id}</span>
        {meta.filter((value) => value !== undefined && value !== "").map((value) => (
          <span key={value}>{value}</span>
        ))}
        {pending === undefined ? null : <PendingMark kind={pending} />}
      </span>
      <ItemDates created={item.created ?? ""} updated={item.updated ?? ""} />
      {links.map((id) => (
        <span key={id} className={classes.link}>
          <span className={classes.id}>{id}</span> <RecordText text={titleOf({ index, id })} mode="marker" lookup={lookup} descriptionId={linkIdsId(id)} />
        </span>
      ))}
      {onSelectTag !== undefined && (item.tags ?? []).length > 0 ? (
        <span className={classes.tags}>
          <TagList values={item.tags} onSelect={onSelectTag} />
        </span>
      ) : null}
      {count > 0 || chosen?.has(item.id) === true ? (
        <span className={classes.marks}>
          {chosen?.has(item.id) === true ? <ChoiceMark /> : null}
          {count > 0 ? <CommentMark count={count} /> : null}
        </span>
      ) : null}
    </div>
  );
};
