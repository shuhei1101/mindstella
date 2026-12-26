// 一覧の画面の外枠。表示形式の切り替え・項目の追加・削除した項目のバー・絞り込みのドロワーと、表の状態を持つ
import { ActionIcon } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type ComponentProps, type ReactNode, type RefCallback } from "react";

import { libraryState } from "@/shared/adapters/libraries";
import { CardSort, cardSortFromParam, cardSortToParam, cardSortToRowSort, INITIAL_CARD_SORT, isCardSortParam, sortItems } from "@/shared/components/card-sort";
import type { DiffMarks } from "@/shared/components/diff-mark";
import { favoriteColumn } from "@/shared/components/list-columns";
import { FilterChips } from "@/shared/components/filter-chips";
import { FilterDrawer, type FilterGroup } from "@/shared/components/filter-drawer";
import { Icon } from "@/shared/components/icon";
import type { BoardPaging } from "@/shared/components/board";
import { ListPager } from "@/shared/components/list-pager";
import type { PresetSaveProps, PresetSaveResult } from "@/shared/components/preset-save";
import { RemovedBand } from "@/shared/components/removed-band";
import { Table, type Row, type TableColumn } from "@/shared/components/table";
import { ViewSwitch, type View } from "@/shared/components/view-switch";
import { isChoice, pendingCommentCounts, type ReviewItem, type Thread } from "@/shared/core/comments";
import { removedOf, unreadChangedIds } from "@/shared/core/diff";
import { favoritesFirst, favoritesOnly } from "@/shared/core/favorites";
import { NEW_ID_PREFIX, type ScreenEdit } from "@/shared/core/edits";
import { isEmbedded } from "@/shared/core/embedded";
import { TAG_FILTER_KEY, TEXT_FILTER_PREFIX, withoutKey, type Filters, type TagMatch } from "@/shared/core/filters";
import { changedColumn, CHANGED_FILTER_KEY, drawerGroups, filterRows, nextSort, sortRows, type ListColumn } from "@/shared/core/list-rows";
import { describeTagExpr, matchesTagExpr, presetChoicesOf, simpleTagsOf } from "@/shared/core/presets";
import { pageOf, pagesHaving } from "@/shared/core/paging";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { workspaceIdOf } from "@/shared/core/workspace-path";
import { KIND_SPECS, type Kind } from "@/shared/core/kinds";
import { tagNames, type Item, type RecordIndex } from "@/shared/core/records";
import { commentsQuery, threadsQuery } from "@/shared/hooks/preview-queries";
import { useDiffView } from "@/shared/hooks/use-diff-view";
import { useFavorites } from "@/shared/hooks/use-favorites";
import { useListScroll } from "@/shared/hooks/use-list-scroll";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import type { PreviewTab } from "@/shared/core/preview-search";
import { useRecordLookup } from "@/shared/hooks/use-record-lookup";
import { useRecords } from "@/shared/hooks/use-records";
import { useScreenEdit } from "@/shared/hooks/use-screen-edit";
import { usePresetSave } from "@/shared/hooks/use-preset-save";
import { useScreenFilters } from "@/shared/hooks/use-screen-filters";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { useFilterCandidatesStore } from "@/shared/stores/filter-candidates-store";
import { siblingOf, useListOrderStore } from "@/shared/stores/list-order-store";
import { DETAIL_PANEL_WIDTH } from "@/shared/stores/panel-width-store";
import { readPrefs, writePrefs } from "@/shared/stores/prefs-store";
import { useUnreadSetIds } from "@/shared/stores/read-changes-store";
import { useRightEntryStore } from "@/shared/stores/right-entry-store";

import classes from "./list-screen.module.css";

/** 画面の外枠が中身に引き渡す値 */
type ListContext = {
  index: RecordIndex;
  /** タイトルの中の ID から記録の項目・スレッドを検索する（部品『記録の文字』の `lookup`） */
  lookup: LookupRecordId;
  view: View;
  shown: Item[];
  filters: Filters;
  tagMatch: TagMatch;
  marks: DiffMarks | undefined;
  comments: Record<string, number>;
  /** 利用者が案を選んだ（送信前のレビュー中か送信済みの）検討事項の ID */
  chosen: ReadonlySet<string>;
  edit: ScreenEdit | null;
  /** 一覧から項目を開く（一覧の並びの前後で移れるように、一覧から開いたマーカーを付ける） */
  onOpen: (id: string) => void;
  /** カード・ボードの並び（`sortRows` の `sort`）。`shown` はこの順 */
  sort: string;
  onOpenAdded: (id: string) => void;
  selectedId: string | undefined;
  /** 押したタグを画面の絞り込みに加える */
  onSelectTag: (name: string) => void;
  /** 一覧のスクロール領域に付ける ref（スクロール位置の復元） */
  scrollRef: RefCallback<HTMLElement>;
  /** 表（並べ替え・列の表示・固定は URL と端末の保存領域で持つ） */
  table: ReactNode;
  /** お気に入りに登録した項目の ID */
  favorites: ReadonlySet<string>;
  /** カードの一覧でお気に入りを先頭に並べるか（`shown` は並べた後の順） */
  favoritesFirst: boolean;
  /** ボードの状態の列ごとのページ */
  paging: BoardPaging;
  /** 項目をお気に入りに登録・解除する */
  onToggleFavorite: (id: string) => void;
  /** 星を押せないか（配る書き出し） */
  favoritesDisabled: boolean;
};

type ListScreenProps = {
  kind: Kind;
  views: { key: View; label: string }[] | null;
  columnsOf: (input: { index: RecordIndex; onOpen: (id: string) => void }) => TableColumn[];
  drawerOpen: boolean;
  onCloseDrawer: () => void;
  /** 表の他の表示形式の中身 */
  content?: (context: ListContext) => ReactNode;
  /** この一覧を描く画面（省くと種類の画面）。絞り込みの条件・スクロール位置・一覧で場所を表示するの依頼を画面ごとに分ける */
  tab?: PreviewTab;
  /** 種類の項目のうち、この画面に並べる項目（省くと全て） */
  rowFilter?: (item: Item) => boolean;
  /** 項目の追加のボタンを出すか（省くと出す） */
  addable?: boolean;
  /** 並べる項目が 1 件も無いときに、表示形式によらず一覧の代わりに出す中身（省くと表示形式ごとの空の表示） */
  emptyContent?: ReactNode;
};

/** 並べる項目が 1 件も無いときに一覧の代わりに出す中身（指定が無い・項目があるときは `null`） */
const emptyOf = ({ emptyContent, count }: { emptyContent: ReactNode | undefined; count: number }): ReactNode => (emptyContent !== undefined && count === 0 ? emptyContent : null);

const asColumns = (columns: TableColumn[]): ListColumn<Row>[] => columns.map((column) => ({ key: column.key, label: column.label, get: column.get ?? ((row) => row[column.key]), ...(column.order === undefined ? {} : { order: column.order }) }));

/** タグのほかに条件（状態・種類・列の文字）があるか */
const hasOtherConditions = (filters: Filters): boolean => Object.entries(filters).some(([key, values]) => key !== TAG_FILTER_KEY && values.length > 0);

/** ドロワーのプリセットの保存。配る書き出しでは出さない */
const presetSaveOf = ({ filters, onSave }: { filters: Filters; onSave: (name: string) => Promise<PresetSaveResult> }): { presetSave?: Omit<PresetSaveProps, "hasTagCondition"> } =>
  isEmbedded() ? {} : { presetSave: { hasOtherConditions: hasOtherConditions(filters), onSave } };

/** 値を条件に加えて履歴に追加する。既にあれば何もしない。タグは押したタグと同じ加え方にする */
const addValue = ({ filters, key, value, setFilters, addTag }: { filters: Filters; key: string; value: string; setFilters: (input: { filters: Filters; push: boolean }) => void; addTag: (tag: string) => void }): void => {
  if (key === TAG_FILTER_KEY) {
    addTag(value);
    return;
  }
  const current = filters[key] ?? [];
  if (!current.includes(value)) setFilters({ filters: { ...filters, [key]: [...current, value] }, push: true });
};

/** 一覧全体のページのキー（ボードは状態をキーにする） */
const LIST_PAGE_KEY = "";

type ListPages = {
  pageOf: (key: string) => number;
  turn: (input: { key: string; page: number }) => void;
  /** ページを切り替えたときに先頭へ戻すスクロール領域に付ける ref */
  attach: RefCallback<HTMLElement>;
};

/** 一覧の今のページ。`signature`（画面・表示形式・条件）が変わったら 1 ページ目に戻す */
const useListPages = ({ signature, scrollRef }: { signature: string; scrollRef: RefCallback<HTMLElement> }): ListPages => {
  const [state, setState] = useState<{ signature: string; pages: Record<string, number> }>({ signature, pages: {} });
  const scroller = useRef<HTMLElement | null>(null);
  const attach = useCallback((node: HTMLElement | null): void => {
    scroller.current = node;
    scrollRef(node);
  }, [scrollRef]);
  const pages = state.signature === signature ? state.pages : {};
  return {
    attach,
    pageOf: (key) => pages[key] ?? 1,
    turn: ({ key, page }) => {
      setState({ signature, pages: { ...pages, [key]: page } });
      // ボードは、切り替えた列の先頭へボードがスクロールする
      if (key === LIST_PAGE_KEY) scroller.current?.scrollTo({ top: 0 });
    },
  };
};

/** 一覧全体（カード・表）の並びから今のページを取り出す。ボードは状態の列ごとに分けるため、全件のまま引き渡す */
const pagedList = ({ view, sorted, cards, orders, page }: { view: View; sorted: Row[]; cards: Item[]; orders: readonly (readonly string[])[]; page: number }): { rows: Row[]; cards: Item[]; order: readonly string[]; page: number } => {
  if (view === "board") return { rows: [], cards, order: [], page: 1 };
  const order = orders[0] ?? [];
  if (view === "table") {
    const rows = pageOf({ items: sorted, page });
    return { rows: rows.items, cards: [], order, page: rows.page };
  }
  const shown = pageOf({ items: cards, page });
  return { rows: [], cards: shown.items, order, page: shown.page };
};

/** 描いている間、絞り込みの値と値を加える処理を全体の検索へ引き渡す。中身が変わったときだけ再登録する */
const PublishCandidates = ({ groups, apply }: { groups: readonly FilterGroup[]; apply: (input: { key: string; value: string }) => void }) => {
  const latest = useRef(apply);
  useLayoutEffect(() => {
    latest.current = apply;
  });
  const publish = useEffectEvent(() => {
    useFilterCandidatesStore.getState().publish({ groups, apply: ({ key, value }) => { latest.current({ key, value }); } });
  });
  const signature = JSON.stringify(groups);
  useEffect(() => {
    publish();
    return useFilterCandidatesStore.getState().clear;
  }, [signature]);
  return null;
};

/** 描いた並びを一覧の並びとして置き換え、画面を離れたら空にする */
const PublishOrders = ({ orders }: { orders: readonly (readonly string[])[] }) => {
  const signature = JSON.stringify(orders);
  const publish = useEffectEvent(() => {
    useListOrderStore.getState().setOrders(orders);
  });
  useEffect(() => {
    publish();
  }, [signature]);
  useEffect(() => useListOrderStore.getState().clear, []);
  return null;
};

type ArrowSiblingsOptions = { root: { current: HTMLElement | null }; tab: PreviewTab; id: string | undefined; orders: readonly (readonly string[])[] };

/** 開いている項目の行・カードにフォーカスがある間の ↑・↓ で、一覧の並びの前後の項目を開く */
const useArrowSiblings = ({ root, tab, id, orders }: ArrowSiblingsOptions): void => {
  const { fromList, openSibling } = usePreviewSearch();
  const onKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    if (event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return;
    // 行・カードの中のタグと星のボタンでは移らない
    if (!(event.target instanceof Element) || event.target.getAttribute("aria-current") !== "true") return;
    const { locating, requestLocate } = useListOrderStore.getState();
    // 前の移動を描き終えるまでに押されたキーで、同じ項目を 2 回追加しない
    if (!fromList || id === undefined || locating !== null) return;
    const sibling = siblingOf({ orders, id });
    const next = event.key === "ArrowUp" ? sibling?.prev : sibling?.next;
    if (next === undefined || next === null) return;
    event.preventDefault();
    openSibling({ id: next });
    requestLocate({ id: next, tab });
  });
  useEffect(() => {
    const element = root.current;
    if (element === null) return undefined;
    const listener = (event: KeyboardEvent): void => { onKeyDown(event); };
    element.addEventListener("keydown", listener);
    return () => { element.removeEventListener("keydown", listener); };
  }, [root]);
};

/** 移動先の要素。ボードは `<mdmark-view>` のカード、表とカードは開いている項目のタイトルのボタン（`data-id` は、ほかの行の「前提」などの ID のボタンも持つ） */
const locatedElement = ({ root, view, id }: { root: HTMLElement; view: View; id: string }): HTMLElement | null => {
  const key = CSS.escape(id);
  return root.querySelector<HTMLElement>(view === "board" ? `mdmark-view [data-key="${key}"]` : `button[data-id="${key}"][aria-current="true"]`);
};

/** 「一覧で場所を表示する」の依頼を受け、開いている項目の行・カードを画面に入れてフォーカスを移す。開いている項目の前後への ↑・↓ の移動も扱う */
const LocatedItem = ({ root, tab, view, id, orders }: ArrowSiblingsOptions & { view: View }) => {
  useArrowSiblings({ root, tab, id, orders });
  const locating = useListOrderStore((state) => state.locating);
  // 今の依頼の項目を描いて受けた時の表示形式
  const received = useRef<{ request: typeof locating; view: View } | null>(null);
  const listed = id !== undefined && orders.some((order) => order.includes(id));
  useEffect(() => {
    if (root.current === null || locating === null) return undefined;
    const list = root.current;
    const { finishLocate } = useListOrderStore.getState();
    const taken = received.current?.request === locating;
    if (locating.tab !== tab || locating.id !== id) {
      // 項目を描いた後に、別の項目・画面へ移ったか項目を閉じた。描く前は、移る前の一覧が先に描き直されても依頼に触らない
      if (taken) finishLocate();
      return undefined;
    }
    const switched = taken && received.current?.view !== view;
    // 絞り込みで除外されている・待つ間に表示形式が切り替わった
    if (!listed || switched) {
      finishLocate();
      return undefined;
    }
    received.current = { request: locating, view };
    const reveal = (): boolean => {
      const target = locatedElement({ root: list, view, id });
      if (target === null) {
        // mdmark を読み込めないボードは、カードの代わりに理由の文を描く
        if (view !== "board" || libraryState("mdmark") !== "failed") return false;
        finishLocate();
        return true;
      }
      (target.closest("tr, [data-card]") ?? target).scrollIntoView({ block: "nearest", inline: "nearest" });
      // 狭い幅では詳細パネルが一覧を覆うため、フォーカスを移さない
      if (window.innerWidth >= DETAIL_PANEL_WIDTH.resizableFrom) target.focus({ preventScroll: true });
      finishLocate();
      return true;
    };
    const observer = new MutationObserver(() => {
      if (reveal()) observer.disconnect();
    });
    // ルーターは項目を移った描画の後に、一覧のスクロール位置を移る前の位置へ戻す。その後の描画で移す
    const frame = requestAnimationFrame(() => {
      if (!reveal()) observer.observe(list, { childList: true, subtree: true });
    });
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      // 待つ間に一覧が画面から削除された（別の種類の画面へ移った）
      if (!list.isConnected && useListOrderStore.getState().locating === locating) finishLocate();
    };
  }, [locating, tab, view, id, listed, root]);
  return null;
};

/** ボードの並び。項目を状態ごとにまとめ、まとめの中は引き渡した順 */
const boardOrders = (items: readonly Item[]): string[][] => {
  const byStatus = new Map<string, string[]>();
  for (const item of items) {
    const key = item.status ?? "";
    byStatus.set(key, [...(byStatus.get(key) ?? []), item.id]);
  }
  return [...byStatus.values()];
};

/** 「お気に入りだけを表示する」がオンならお気に入りの行だけにする */
const onlyFavoritesIfSet = <T extends { id: string }>({ rows, favorites }: { rows: T[]; favorites: { ids: ReadonlySet<string>; only: boolean } }): T[] => (favorites.only ? favoritesOnly({ items: rows, favorites: favorites.ids }) : rows);

/** 「お気に入りだけを表示する」の間だけ、絞り込みのチップに「お気に入りのみ」を出す引数 */
const favoritesChipOf = (favorites: { only: boolean; clearOnly: () => void }): { onClearFavoritesOnly?: () => void } => (favorites.only ? { onClearFavoritesOnly: favorites.clearOnly } : {});

/** カード・ボードの表示で受け付けない `sort`（表の列の並べ替え）は、無いものとして URL から除外する（置き換える） */
const useDropCardSort = ({ view, sort, setSort }: { view: View; sort: string | undefined; setSort: (input: { sort: string | undefined; replace: boolean }) => void }): void => {
  useEffect(() => {
    if (view !== "table" && sort !== undefined && !isCardSortParam(sort)) setSort({ sort: undefined, replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 表示形式と並べ替えが変わったときだけ確認する
  }, [view, sort]);
};

/** カード・ボードの表示のときだけ「並べ替え」を出す */
const CardSortControl = ({ shown, ...props }: { shown: boolean } & ComponentProps<typeof CardSort>) => (shown ? <CardSort {...props} /> : null);

/** カード・ボードの「並べ替え」の並び（資料は更新日時の新しい順、ほかは連番が既定）と、詳細の一覧の並びの前後に使用する描いた並び */
const listOrders = ({ kind, view, sort, filtered, sorted, favorites }: { kind: Kind; view: View; sort: string | undefined; filtered: Item[]; sorted: Row[]; favorites: { ids: ReadonlySet<string>; first: boolean } }) => {
  const initialCardSort = INITIAL_CARD_SORT[kind];
  const cardSort = cardSortFromParam({ sort, initial: initialCardSort });
  const cardRowSort = cardSortToRowSort(cardSort);
  const sortedCards = view === "table" ? [] : sortItems({ items: filtered, sort: cardRowSort });
  // カードの一覧だけお気に入りを先頭に並べる（ボードは並びを変えない）
  const cards = view === "cards" && favorites.first ? favoritesFirst({ items: sortedCards, favorites: favorites.ids }) : sortedCards;
  const orders = view === "table" ? [sorted.map((row) => row.id)] : view === "board" ? boardOrders(cards) : [cards.map((item) => item.id)];
  return { initialCardSort, cardSort, cardRowSort, cards, orders };
};

/** 未読のまとまりで追加・変更された項目に絞る「変更」の列（表には出さず、絞り込みとドロワーの条件だけに使用する。配る書き出しでは出さない） */
const changedColumns = ({ index, unreadSets }: { index: RecordIndex; unreadSets: readonly string[] }): ListColumn<Row>[] =>
  isEmbedded() ? [] : [changedColumn<Row>(unreadChangedIds({ changes: index.data.changes, unread: unreadSets }))];

/** 項目追加のボタン（アイコンだけ）。表では列の表示のボタンの左、ほかの見せ方では切り替えの帯の右端に配置する */
const AddItemButton = ({ kind, edit, shown, className }: { kind: Kind; edit: ScreenEdit | null; shown: boolean; className?: string }) =>
  edit === null || !shown ? null : (
    <ActionIcon variant="default" data-focus="add-item" aria-label={`${KIND_SPECS[kind].label}の項目を追加`} data-tooltip="項目追加" className={className} onClick={edit.onAdd}>
      <Icon name="plus" />
    </ActionIcon>
  );

export const ListScreen = ({ kind, tab = kind, views, columnsOf, drawerOpen, onCloseDrawer, content, rowFilter, addable = true, emptyContent }: ListScreenProps) => {
  const { search, openItem, closeItem, setSort, setView } = usePreviewSearch();
  const { index } = useRecords();
  // 「変更」の条件に使用する未読のまとまり（配る書き出しでは条件を出さない）
  const unreadSets = useUnreadSetIds({ workspace: workspaceIdOf(), setIds: index?.data.changes.sets.map((set) => set.id) ?? [] });
  const record = useRecordLookup({ index, onOpenItem: (id) => { openItem({ id }); } });
  const { point } = useDiffView();
  const { filters, tagMatch, setFilters, setTagMatch, clearAll, setTextFilter, commitTextFilter, addTag, tagExpr, setTagExpr } = useScreenFilters(tab);
  const view = search.view ?? views?.[0]?.key ?? "table";
  // 一覧のスクロール位置は画面と表示形式ごとに残し、記録を読み込み終えて行を描いたら戻す
  const scrollRef = useListScroll({ key: `${tab}:${view}`, ready: index !== null });
  const listRef = useRef<HTMLDivElement>(null);
  const favorites = useFavorites();
  const pages = useListPages({ signature: JSON.stringify([tab, view, filters, tagMatch, tagExpr, search.sort, favorites.first, favorites.only]), scrollRef });
  useDropCardSort({ view, sort: search.sort, setSort });
  const onSelectTag = (name: string): void => {
    addTag({ tag: name });
  };
  const savePreset = usePresetSave(tagExpr);
  const comments = useQuery(commentsQuery());
  // スレッドは外枠が読み込む。配る書き出しでは数えない
  const threads = useQuery({ ...threadsQuery(), enabled: !isEmbedded() });
  const startAdd = useEditSessionStore((state) => state.startAdd);
  const openAdded = useEditSessionStore((state) => state.openAdded);
  const closeAdd = useEditSessionStore((state) => state.closeAdd);
  const enter = useRightEntryStore((state) => state.enter);
  const [saved, setSaved] = useState(() => readPrefs().columns?.[kind]);
  const onAdd = useCallback(() => {
    closeItem();
    enter(false);
    startAdd(kind);
  }, [closeItem, enter, startAdd, kind]);
  const openItemFromList = (id: string): void => {
    closeAdd();
    openItem({ id, fromList: true });
  };
  const onOpenAdded = (id: string): void => {
    closeItem();
    enter(false);
    openAdded({ kind, target: id });
  };
  // 差分の表示の間と配る書き出しは項目の追加を出さない
  const edit = useScreenEdit({ kind, diffActive: point !== null || isEmbedded(), onAdd });
  // 詳細パネルの件数と同じ数え方にする
  const counts = useMemo(() => {
    if (isEmbedded()) return {};
    const pending = comments.data?.status === 200 ? ((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? []) : [];
    const threadList = threads.data?.status === 200 ? ((threads.data.data.threads as unknown as Thread[] | undefined) ?? []) : [];
    return pendingCommentCounts({ pending, threads: threadList });
  }, [comments.data, threads.data]);
  // 案の選択のマーカーは、送信前の案の選択と、記録の送信済みの利用者の選択を数える
  const chosen = useMemo(() => {
    const result = new Set<string>();
    for (const item of comments.data?.status === 200 ? ((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? []) : []) {
      if (typeof item.target === "string" && isChoice(item)) result.add(item.target);
    }
    for (const decision of index?.data.decisions ?? []) {
      if ((decision as { user_choice?: unknown }).user_choice !== undefined) result.add(decision.id);
    }
    return result;
  }, [comments.data, index]);
  const columnsWithFavorite = (records: RecordIndex): TableColumn[] => [favoriteColumn({ favorites: favorites.ids, onToggle: favorites.toggle, disabled: favorites.disabled }), ...columnsOf({ index: records, onOpen: (id) => { openItem({ id }); } })];
  const columnKeys = index === null ? null : columnsWithFavorite(index).map((column) => column.key);
  // 記録に合わない並べ替えの列は URL から除外する
  useEffect(() => {
    if (search.sort !== undefined && columnKeys !== null && !columnKeys.includes(search.sort.replace(/^-/, ""))) setSort({ sort: undefined, replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 列の並びと並べ替えが変わったときだけ確認する
  }, [search.sort, columnKeys?.join()]);
  if (index === null) return null;
  const columns = columnsWithFavorite(index);
  const presets = index.data.settings.presets ?? [];
  const changed = changedColumns({ index, unreadSets });
  const list = [...asColumns(columns), ...changed];
  // 追加する項目は絞り込みに関わらず先頭に配置する
  const rows = index.data[kind].filter((item) => !item.id.startsWith(NEW_ID_PREFIX) && (rowFilter === undefined || rowFilter(item))) as unknown as Row[];
  // 簡易で表せないタグの式は、簡易の条件の代わりに式で絞る
  const complexExpr = tagExpr !== null && simpleTagsOf(tagExpr) === null ? tagExpr : null;
  const matched = filterRows({ rows, columns: list, filters, tagMatch }).filter((row) => complexExpr === null || matchesTagExpr({ tags: tagNames((row as unknown as Item).tags), filter: complexExpr }));
  // 「お気に入りだけを表示する」はカード・ボード・表のどれでも絞る
  const filtered = onlyFavoritesIfSet({ rows: matched, favorites });
  const exprChip = complexExpr === null ? {} : { tagExprText: describeTagExpr(complexExpr), onClearTagExpr: () => { setTagExpr({ expr: null }); } };
  // 「お気に入りだけを表示する」の間は、絞り込みのチップの先頭に「お気に入りのみ」を出す
  const favoritesChip = favoritesChipOf(favorites);
  const sorted = sortRows({ rows: filtered, columns: list, sort: search.sort });
  const { initialCardSort, cardSort, cardRowSort, cards, orders } = listOrders({ kind, view, sort: search.sort, filtered: filtered as unknown as Item[], sorted, favorites });
  const marks: DiffMarks | undefined = point === null ? undefined : Object.fromEntries([...[...point.added].map((id) => [id, "new"] as const), ...[...point.changed].map((id) => [id, "changed"] as const)]);
  const changedIds = new Set(Object.keys(marks ?? {}));
  const { rows: pagedRows, cards: shownCards, order: listOrder, page: listPage } = pagedList({ view, sorted, cards, orders, page: pages.pageOf(LIST_PAGE_KEY) });
  const boardPaging: BoardPaging = { pageOf: pages.pageOf, onChange: ({ status, page }) => { pages.turn({ key: status, page }); }, changed: changedIds };
  const hidden = saved?.hidden ?? columns.filter((column) => column.hidden === true).map((column) => column.key);
  const pinTo = saved?.pinTo ?? null;
  const store = (next: { hidden: string[]; pinTo: string | null } | undefined): void => {
    const all = { ...(readPrefs().columns ?? {}) };
    if (next === undefined) Reflect.deleteProperty(all, kind);
    else all[kind] = next;
    writePrefs({ columns: all });
    setSaved(next);
  };
  const labels = { ...Object.fromEntries(columns.map((column) => [column.key, column.label])), [CHANGED_FILTER_KEY]: "変更" };
  const table = (
    <Table
      actions={<AddItemButton kind={kind} edit={edit} shown={addable && view === "table"} />}
      kind={kind}
      lookup={record.lookup}
      columns={columns}
      rows={pagedRows}
      sort={search.sort === undefined ? null : { key: search.sort.replace(/^-/, ""), dir: search.sort.startsWith("-") ? "desc" : "asc" }}
      filters={filters}
      pinTo={pinTo}
      hiddenColumns={hidden}
      marks={marks}
      comments={counts}
      chosen={chosen}
      pendingMarks={edit?.marks}
      onSort={(key) => { setSort({ sort: nextSort({ sort: search.sort, key }) }); }}
      onFilter={(next) => { setFilters({ filters: next }); }}
      onPin={(key) => { store({ hidden, pinTo: pinTo === key ? null : key }); }}
      onHiddenColumnsChange={(next) => { store({ hidden: next, pinTo }); }}
      onResetColumns={() => {
        store(undefined);
        setSort({ sort: undefined, replace: true });
      }}
      onOpenItem={({ id }) => { openItemFromList(id); }}
      selectedId={search.id}
      addedRows={edit?.adds ?? []}
      onOpenAdded={onOpenAdded}
      tagMatch={tagMatch}
      onSelectTag={onSelectTag}
      scrollRef={view === "table" ? pages.attach : undefined}
      {...exprChip}
      {...favoritesChip}
    />
  );
  const conditions = columns.filter((column) => column.filterable === true);
  const groups = drawerGroups({ rows, columns: list, conditions: [...changed, ...asColumns(conditions)], filters, tagMatch });
  const applyCandidate = ({ key, value }: { key: string; value: string }): void => {
    addValue({ filters, key, value, setFilters, addTag: (tag) => { addTag({ tag }); } });
  };
  return (
    <div ref={listRef} className={classes.screen}>
      {/* ドロワーの後ろは操作できなくする */}
      <div className={classes.behind} inert={drawerOpen}>
        <div className={classes.toolbar}>
          {views === null ? null : <ViewSwitch views={views} current={view} onChange={setView} />}
          <CardSortControl shown={view !== "table" && content !== undefined} value={cardSort} onChange={(next) => { setSort({ sort: cardSortToParam({ value: next, initial: initialCardSort }) }); }} />
          <AddItemButton kind={kind} edit={edit} shown={addable && view !== "table"} className={classes.addItemButton} />
        </div>
        {view === "table" ? null : <FilterChips filters={filters} labels={labels} tagMatch={tagMatch} onFilter={(next) => { setFilters({ filters: next }); }} {...exprChip} {...favoritesChip} />}
        <RemovedBand items={removedOf({ point, kind })} lookup={record.lookup} onOpen={record.onOpen} />
        {emptyOf({ emptyContent, count: rows.length }) ?? (view === "table" || content === undefined ? table : content({ index, lookup: record.lookup, view, shown: shownCards, sort: cardRowSort, filters, tagMatch, marks, comments: counts, chosen, edit, onOpen: openItemFromList, onOpenAdded, selectedId: search.id, onSelectTag, scrollRef: pages.attach, table, paging: boardPaging, favorites: favorites.ids, favoritesFirst: favorites.first, onToggleFavorite: favorites.toggle, favoritesDisabled: favorites.disabled }))}
        <div className={classes.pager}>
          <ListPager label={`${KIND_SPECS[kind].label}の一覧`} total={listOrder.length} page={listPage} changedPages={pagesHaving({ order: listOrder, ids: changedIds })} onChange={(page) => { pages.turn({ key: LIST_PAGE_KEY, page }); }} />
        </div>
        <PublishOrders orders={orders} />
        <LocatedItem root={listRef} tab={tab} view={view} id={search.id} orders={orders} />
        <PublishCandidates groups={groups} apply={applyCandidate} />
      </div>
      {drawerOpen ? (
        <FilterDrawer
          groups={groups}
          selected={filters}
          total={rows.length}
          shown={filtered.length}
          tagMatch={tagMatch}
          onTagMatchChange={setTagMatch}
          presets={presetChoicesOf({ presets, rowTags: rows.map((row) => tagNames((row as unknown as Item).tags)), current: tagExpr })}
          onApplyPreset={(name) => {
            const preset = presets.find((one) => one.name === name);
            if (preset !== undefined) setTagExpr({ expr: preset.filter, push: true });
          }}
          {...presetSaveOf({ filters, onSave: savePreset })}
          tagExpr={tagExpr}
          onTagExprChange={(expr) => { setTagExpr({ expr, push: true }); }}
          texts={columns.filter((column) => column.filterable !== true && column.key !== "id").map((column) => ({ key: column.key, label: column.label, value: filters[`${TEXT_FILTER_PREFIX}${column.key}`]?.[0] ?? "" }))}
          onToggleValue={({ key, value }) => {
            const current = filters[key] ?? [];
            const next = current.includes(value) ? current.filter((candidate) => candidate !== value) : [...current, value];
            setFilters({ filters: next.length === 0 ? withoutKey({ filters, key }) : { ...filters, [key]: next }, push: true });
          }}
          onClearGroup={(key) => {
            if (key === TAG_FILTER_KEY) setTagExpr({ expr: null, push: true });
            else setFilters({ filters: withoutKey({ filters, key }), push: true });
          }}
          onClearAll={clearAll}
          onClose={onCloseDrawer}
          onTextChange={setTextFilter}
          onTextCommit={commitTextFilter}
        />
      ) : null}
    </div>
  );
};
