// search の読み書き。履歴に追加するかをインターフェース定義『SPAを開く』の制約「履歴」のとおりに分ける
import { getRouteApi, useRouter, useRouterState, type HistoryState } from "@tanstack/react-router";

import { claudeMdTrailEntry } from "@/shared/core/claude-md";
import { pagePatchOf, type ListPages, type PageTurn } from "@/shared/core/paging";
import { defaultViewOf, type PreviewSearch, type PreviewTab } from "@/shared/core/preview-search";
import { useListOrderStore } from "@/shared/stores/list-order-store";
import { useRightEntryStore } from "@/shared/stores/right-entry-store";
import { readListPages } from "@/shared/stores/screen-state-store";

const route = getRouteApi("/");

/** 詳細パネルと全画面の中で閲覧した項目（CLAUDE.md のペインはコメントの向け先の値）と、今の位置。その履歴の項目の `history.state` に持つ。`seqs` は各位置の項目を開いた履歴の行の連番 */
type DetailTrail = { items: string[]; position: number; seqs?: number[] };

const EMPTY_TRAIL: DetailTrail = { items: [], position: -1, seqs: [] };

declare module "@tanstack/react-router" {
  // 宣言のマージで history.state の型を追加するには interface が要る
  // eslint-disable-next-line @typescript-eslint/consistent-type-definitions
  interface HistoryState {
    trail?: DetailTrail;
    /** 一覧（表・ボード・カード）から開いた項目か */
    fromList?: boolean;
    /** 履歴の行の連番。追加するたびに 1 増やし、置き換えでは変えない */
    seq?: number | undefined;
    /** タブの帯でタブを押して選んだ画面か（開いた資料に合わせてタブを置き換えない） */
    tabPicked?: boolean;
  }
}

/** search の変更 */
type Patch = Partial<PreviewSearch>;

/** 一覧を 1 ページ目に戻す変更 */
const FIRST_PAGE = { page: undefined, pages: undefined } as const satisfies Patch;

/** コメントの一覧の中の値を除外する変更（左のパネルを閉じる・ほかのパネルに切り替えるとき） */
const COMMENTS_CLOSED = { thread: undefined, review: undefined, tstatus: undefined, ttag: undefined, tpage: undefined } as const satisfies Patch;

/** 絞り込み・並べ替えを除外し、既定の表示形式にする変更（画面を移るとき） */
const CONDITIONS_CLEARED = { view: undefined, f: {}, sort: undefined, tagmatch: undefined, tx: undefined } as const satisfies Patch;

/** タグの条件（`f.tags`・`tagmatch`・`tx`） */
type TagCondition = { f: Record<string, string>; tagmatch: PreviewSearch["tagmatch"]; tx: string | undefined };

/** 音声入力の入力欄の画面（詳細パネル・詳細の全画面の項目か、CLAUDE.md のペインか、コメントの一覧のスレッドか新規スレッド）。CLAUDE.md の一覧を取得できていない間は、ペインの代わりに「CLAUDE.md」タブを開く */
export type VoiceTarget = { item: string; full: boolean } | { rule: string } | { tab: "claude-md" } | { thread: string | null } | { review: true };

/** search と操作 */
type PreviewSearchApi = {
  search: PreviewSearch;
  /** 閲覧した項目の向きに項目があるか（`history.state` の `trail` から決める） */
  canBack: boolean;
  canForward: boolean;
  /** 今の履歴の行が一覧から開いた項目か */
  fromList: boolean;
  /** 今の履歴の行が、タブを押して選んだマーカーを持つか */
  tabPicked: boolean;
  /** 項目を開く・移る（履歴に追加する）。一覧から開くときは `fromList`、詳細パネルか左のパネルの中から開くときは `within` を引き渡す */
  openItem: (input: { id: string; fromList?: boolean; within?: boolean }) => void;
  /** 一覧の並びの前後の項目を開く（履歴に追加する）。`within` は `openItem` と同じ。`turn` を引き渡すと、同じ移動で一覧をその項目のあるページにする */
  openSibling: (target: { id: string; within?: boolean; turn?: PageTurn | null }) => void;
  /** 詳細の履歴の 1 つ前・後の項目へ戻る・進む（間の絞り込み・並べ替え・ページの履歴を飛ばし、今の条件と画面を残す） */
  backItem: () => void;
  forwardItem: () => void;
  /** 右のペインの詳細と CLAUDE.md を閉じる（置き換える） */
  closeItem: () => void;
  /** タブを押して画面を移る（置き換える）。`id`・`diff` を残し、`view`・`f.{列}`・`sort` を除外し、移る先の画面で保持しているページと、タブを押して選んだマーカーを付ける */
  setTab: (tab: PreviewTab) => void;
  /** 一覧で場所を表示する。画面が今と違えば `setTab` と同じく移り（置き換える）、同じなら search を変えない */
  locateItem: (tab: PreviewTab) => void;
  /** 表示形式を切り替え、その表示形式のページにする（置き換える） */
  setView: (input: { view: PreviewSearch["view"]; pages: ListPages }) => void;
  /** ページを切り替えて履歴に追加する */
  turnPage: (turn: PageTurn) => void;
  /** ページを切り替える（置き換える） */
  showPage: (turn: PageTurn) => void;
  /** カード・表と全ての列のページをまとめて書き換える（置き換える） */
  replacePages: (pages: ListPages) => void;
  setFull: (full: boolean) => void;
  setHeading: (h: string | undefined) => void;
  /** 絞り込みの条件を書き換える（置き換える）。絞り込みと並べ替えの操作は、同じ移動で一覧を 1 ページ目に戻す。`tagmatch` を指定すると組み合わせ方も同じ移動で書き換える */
  setFilters: (input: { filters: Record<string, string>; tagmatch?: PreviewSearch["tagmatch"] }) => void;
  /** 絞り込みの条件を変えて履歴に追加する */
  pushFilters: (f: Record<string, string>) => void;
  /** タグの組み合わせ方を書き換える（置き換える）。`all` は `tagmatch` を除外する */
  setTagMatch: (tagmatch: PreviewSearch["tagmatch"]) => void;
  /** タグの条件の式 `tx` を書き換えて履歴に追加する（タグを押して絞り込むとき） */
  pushTagExpr: (tx: string) => void;
  /** タグの条件（`f.tags`・`tagmatch`・`tx`）をまとめて書き換える（置き換える）。`keepPages` を引き渡すとページを残す（画面へ入ったときの復元） */
  setTagCondition: (input: TagCondition & { keepPages?: boolean }) => void;
  /** タグの条件（`f.tags`・`tagmatch`・`tx`）をまとめて書き換えて履歴に追加する（ドロワーで変えるとき） */
  pushTagCondition: (patch: TagCondition) => void;
  /** タグの組み合わせ方を書き換えて履歴に追加する（ドロワーで変えるとき）。`all` は `tagmatch` を除外する */
  pushTagMatch: (tagmatch: PreviewSearch["tagmatch"]) => void;
  /** 表の並べ替えを変えて履歴に追加する。`replace` を引き渡すと置き換える（列が無くなった並びの解除・初期設定に戻すとき）。`keepPages` を引き渡すとページを残す（並びが変わらないとき） */
  setSort: (input: { sort: string | undefined; replace?: boolean; keepPages?: boolean }) => void;
  setDiff: (diff: string | undefined) => void;
  /** 左のパネルを開閉する（置き換える）。コメントの一覧でないときは、一覧の中の値を除外する */
  setPanel: (panel: PreviewSearch["panel"]) => void;
  /** 右のペインに CLAUDE.md を開く（`rule` は一覧の `id`。履歴に追加する）。null で閉じる（置き換える）。開くときは詳細を閉じ、`closePanel` を引き渡すと左のパネルも閉じる */
  setRule: (input: { rule: string | null; closePanel?: boolean }) => void;
  /** コメントの一覧の中の画面と絞り込み・ページを移る（置き換える）。絞り込みを変えると 1 ページ目に戻す */
  setComments: (patch: Pick<Patch, "thread" | "review" | "tstatus" | "ttag" | "tpage">) => void;
  /** 別の画面の項目か一覧を開く（履歴に追加する） */
  openList: (input: { tab: PreviewTab; patch: Patch }) => void;
  /** 記録に合わない値を除外した search へ置き換える */
  replaceSearch: (search: PreviewSearch) => void;
  /** 音声入力の入力欄の画面を開く（項目を開くときは履歴に追加し、パネルの中を移るときは置き換える） */
  openVoiceInput: (target: VoiceTarget) => void;
  /** コメントの一覧を開き、スレッドを引き渡せばそのスレッドを開く（履歴に追加する） */
  openThread: (thread: string | null) => void;
  /** 全体の検索を開閉し、検索の言葉を書き換える（置き換える） */
  setSearch: (patch: Pick<Patch, "search" | "q">) => void;
  /** 全体の検索の結果の項目を、その種類の画面（`undefined` は概要）で開く。画面が今と違えば履歴に追加し、同じなら置き換える。`diff` と左のパネルを残し、ほかの値を除外して、移る先の画面で保持しているページを付ける */
  openFromSearch: (input: { tab: PreviewTab | undefined; id: string }) => void;
};

export const usePreviewSearch = (): PreviewSearchApi => {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  const router = useRouter();
  const location = useRouterState({ select: (state) => state.location.state });
  const seq = location.seq ?? 0;
  // 詳細の履歴を持たない行（URL を直接開いた）は、開いている項目か CLAUDE.md だけの履歴にする
  const opened = search.id ?? (search.rule === undefined ? undefined : claudeMdTrailEntry(search.rule));
  const trail: DetailTrail = location.trail ?? (opened === undefined ? EMPTY_TRAIL : { items: [opened], position: 0, seqs: [seq] });
  const tabPicked = location.tabPicked === true;
  // 項目を変えない移動では、閲覧した項目の履歴と、一覧から開いたマーカー・タブを押して選んだマーカーを引き継ぎ、追加するときは連番を 1 増やす
  const keepTrail =
    (replace: boolean) =>
    (previous: HistoryState | undefined): HistoryState => ({
      ...previous,
      ...(previous?.trail === undefined ? {} : { trail: previous.trail }),
      seq: replace ? (previous?.seq ?? 0) : (previous?.seq ?? 0) + 1,
    });
  const apply = ({ patch, replace }: { patch: Patch; replace: boolean }): void => {
    void navigate({ search: (previous) => ({ ...previous, ...patch }), replace, state: keepTrail(replace) });
  };
  // 詳細の履歴の位置を `delta` だけ動かし、移った後に今の画面と絞り込み・並べ替え・ページで置き換える。タブを押して選んだ画面を残すため、今の行のマーカーも引き渡す
  const goItem = (position: number): void => {
    const target = trail.seqs?.[position];
    if (target === undefined) return;
    const delta = target - seq;
    if (delta === 0) return;
    const keep: Patch = { tab: search.tab, view: search.view, f: search.f, tagmatch: search.tagmatch, tx: search.tx, sort: search.sort, page: search.page, pages: search.pages };
    const unsubscribe = router.history.subscribe(() => {
      unsubscribe();
      void navigate({ search: (previous) => ({ ...previous, ...keep }), replace: true, state: (previous) => ({ ...keepTrail(true)(previous), tabPicked: tabPicked || previous.tabPicked === true }) });
    });
    router.history.go(delta);
  };
  // 詳細の履歴の今の位置の後ろに `entry` を追加し、`patch` で search を書き換えて履歴に追加する
  const pushTrail = ({ entry, patch, fromList }: { entry: string; patch: Patch; fromList: boolean }): void => {
    const nextSeq = seq + 1;
    const items = [...trail.items.slice(0, trail.position + 1), entry];
    const seqs = [...(trail.seqs ?? []).slice(0, trail.position + 1), nextSeq];
    const next: DetailTrail = { items, position: trail.position + 1, seqs };
    // 戻った先で「進む」を押せるよう、今の履歴の項目にも次の項目を残す。続く追加とまとめられて消えないよう、先に書き出す
    const current = router.history.location;
    router.history.replace(current.href, { ...current.state, trail: { items, position: trail.position, seqs } }, { ignoreBlocker: true });
    router.history.flush();
    void navigate({ search: (previous) => ({ ...previous, ...patch }), state: (previous) => ({ ...previous, trail: next, fromList, tabPicked: false, seq: nextSeq }) });
  };
  // 右のパネルを、パネルの中と外のどちらから開いたかを記録する（閉じた後にフォーカスを移す場所が変わる）
  const { enter } = useRightEntryStore.getState();
  const openListed = ({ id, fromList, within, pages }: { id: string; fromList: boolean; within: boolean; pages: Patch }): void => {
    enter(within);
    // 描かれないまま残る依頼を終える（続けて移る側は、この後に依頼し直す）
    useListOrderStore.getState().finishLocate();
    pushTrail({ entry: id, patch: { id, full: search.full, h: undefined, rule: undefined, ...pages }, fromList });
  };
  // 詳細を閉じて CLAUDE.md を開き、詳細の履歴に追加する
  const openRule = ({ rule, panel }: { rule: string; panel: Patch }): void => {
    pushTrail({ entry: claudeMdTrailEntry(rule), patch: { ...panel, rule, id: undefined, full: undefined, h: undefined }, fromList: false });
  };
  const currentTab = search.tab ?? "overview";
  // 画面を移ったときに付ける、その画面で保持しているページ。同じ画面で絞り込みを除外する移動では 1 ページ目に戻す
  const pagesIn = (tab: PreviewTab): Patch => {
    const filtered = Object.keys(search.f).length > 0 || search.tx !== undefined;
    return tab === currentTab && filtered ? FIRST_PAGE : { ...FIRST_PAGE, ...readListPages({ tab, view: defaultViewOf(tab) }) };
  };
  return {
    search,
    canBack: trail.position > 0,
    canForward: trail.position < trail.items.length - 1,
    fromList: location.fromList === true,
    tabPicked,
    openItem: ({ id, fromList = false, within = false }) => {
      openListed({ id, fromList, within, pages: {} });
    },
    openSibling: ({ id, within = false, turn = null }) => {
      openListed({ id, fromList: true, within, pages: turn === null ? {} : pagePatchOf({ current: search, turn }) });
    },
    backItem: () => {
      goItem(trail.position - 1);
    },
    forwardItem: () => {
      goItem(trail.position + 1);
    },
    closeItem: () => {
      useListOrderStore.getState().finishLocate();
      void navigate({ search: (previous) => ({ ...previous, id: undefined, full: undefined, h: undefined, rule: undefined }), replace: true, state: (previous) => ({ ...previous, trail: EMPTY_TRAIL }) });
    },
    setTab: (tab) => {
      void navigate({
        search: (previous) => ({ ...previous, tab, ...CONDITIONS_CLEARED, ...pagesIn(tab) }),
        replace: true,
        state: (previous) => ({ ...keepTrail(true)(previous), tabPicked: true }),
      });
    },
    locateItem: (tab) => {
      const patch: Patch = tab === currentTab ? {} : { tab, ...CONDITIONS_CLEARED, ...pagesIn(tab) };
      void navigate({ search: (previous) => ({ ...previous, ...patch }), replace: true, state: (previous) => ({ ...keepTrail(true)(previous), fromList: true }) });
    },
    setView: ({ view, pages }) => {
      apply({ patch: { view, ...FIRST_PAGE, ...pages }, replace: true });
    },
    turnPage: (turn) => {
      apply({ patch: pagePatchOf({ current: search, turn }), replace: false });
    },
    showPage: (turn) => {
      apply({ patch: pagePatchOf({ current: search, turn }), replace: true });
    },
    replacePages: (pages) => {
      apply({ patch: { ...FIRST_PAGE, ...pages }, replace: true });
    },
    setFull: (full) => {
      apply({ patch: { full: full ? "1" : undefined }, replace: true });
    },
    setHeading: (h) => {
      apply({ patch: { h }, replace: true });
    },
    setFilters: ({ filters, ...tagCondition }) => {
      apply({ patch: { f: filters, ...tagCondition, ...FIRST_PAGE }, replace: true });
    },
    pushFilters: (f) => {
      apply({ patch: { f, ...FIRST_PAGE }, replace: false });
    },
    pushTagExpr: (tx) => {
      apply({ patch: { tx, ...FIRST_PAGE }, replace: false });
    },
    setTagCondition: ({ keepPages, ...patch }) => {
      apply({ patch: { ...patch, ...(keepPages === true ? {} : FIRST_PAGE) }, replace: true });
    },
    setTagMatch: (tagmatch) => {
      apply({ patch: { tagmatch, ...FIRST_PAGE }, replace: true });
    },
    pushTagCondition: (patch) => {
      apply({ patch: { ...patch, ...FIRST_PAGE }, replace: false });
    },
    pushTagMatch: (tagmatch) => {
      apply({ patch: { tagmatch, ...FIRST_PAGE }, replace: false });
    },
    setSort: ({ sort, replace, keepPages }) => {
      apply({ patch: { sort, ...(keepPages === true ? {} : FIRST_PAGE) }, replace: replace === true });
    },
    setDiff: (diff) => {
      apply({ patch: { diff }, replace: true });
    },
    setPanel: (panel) => {
      apply({ patch: panel === "comments" ? { panel } : { panel, ...COMMENTS_CLOSED }, replace: true });
    },
    setRule: ({ rule, closePanel }) => {
      if (rule === null) {
        apply({ patch: { rule: undefined }, replace: true });
        return;
      }
      const panel: Patch = closePanel === true ? { panel: undefined, ...COMMENTS_CLOSED } : {};
      if (search.rule !== rule || search.id !== undefined) openRule({ rule, panel });
      // 開いているファイル: 履歴に追加せず、左のパネルだけを閉じる
      else if (closePanel === true) apply({ patch: panel, replace: true });
    },
    setComments: (patch) => {
      const filtered = "tstatus" in patch || "ttag" in patch;
      apply({ patch: { ...(filtered ? { tpage: undefined } : {}), ...patch }, replace: true });
    },
    openList: ({ tab, patch }) => {
      enter(false);
      const next = patch.id === undefined ? EMPTY_TRAIL : { items: [patch.id], position: 0, seqs: [seq + 1] };
      void navigate({ search: { f: {}, tab, ...patch }, state: (previous) => ({ ...previous, trail: next, fromList: false, tabPicked: false, seq: seq + 1 }) });
    },
    replaceSearch: (next) => {
      void navigate({ search: next, replace: true, state: keepTrail(true) });
    },
    setSearch: (patch) => {
      apply({ patch, replace: true });
    },
    openThread: (thread) => {
      apply({ patch: { panel: "comments", thread: thread ?? undefined, review: undefined }, replace: true });
    },
    openVoiceInput: (target) => {
      // 修正の入力をレビュー中の書き込みの画面で録音した
      if ("review" in target) {
        apply({ patch: { panel: "comments", thread: undefined, review: "1" }, replace: true });
        return;
      }
      if ("thread" in target) {
        apply({ patch: { panel: "comments", thread: target.thread ?? undefined, review: undefined }, replace: true });
        return;
      }
      if ("tab" in target) {
        const patch: Patch = { tab: target.tab, ...CONDITIONS_CLEARED, ...pagesIn(target.tab), id: undefined, full: undefined, h: undefined, rule: undefined, panel: undefined, ...COMMENTS_CLOSED };
        // そのタブで詳細もペインも開いていなければ、左のパネルだけを閉じる
        const replace = currentTab === target.tab && search.id === undefined && search.rule === undefined;
        void navigate({
          search: (previous) => ({ ...previous, ...patch }),
          replace,
          state: (previous) => ({ ...keepTrail(replace)(previous), fromList: false, tabPicked: false }),
        });
        return;
      }
      if ("rule" in target) {
        const panel: Patch = { panel: undefined, ...COMMENTS_CLOSED };
        // そのファイルを開いていれば左のパネルだけを閉じ、開いていなければ詳細を閉じて履歴に追加する
        if (search.rule === target.rule && search.id === undefined) apply({ patch: panel, replace: true });
        else openRule({ rule: target.rule, panel });
        return;
      }
      const full = target.full ? "1" : undefined;
      if (search.id === target.item && search.full === full) {
        apply({ patch: { panel: undefined, ...COMMENTS_CLOSED }, replace: true });
        return;
      }
      enter(false);
      const items = [...trail.items.slice(0, trail.position + 1), target.item];
      void navigate({ search: (previous) => ({ ...previous, id: target.item, full, h: undefined, rule: undefined, panel: undefined, ...COMMENTS_CLOSED }), state: (previous) => ({ ...previous, trail: { items, position: trail.position + 1, seqs: [...(trail.seqs ?? []).slice(0, trail.position + 1), seq + 1] }, fromList: false, tabPicked: false, seq: seq + 1 }) });
    },
    openFromSearch: ({ tab, id }) => {
      enter(false);
      const { diff, panel, thread, review, tstatus, ttag, tpage } = search;
      const next: PreviewSearch = { f: {}, tab, id, diff, panel, thread, review, tstatus, ttag, tpage, ...pagesIn(tab ?? "overview") };
      const same = (tab ?? "overview") === currentTab;
      const nextSeq = same ? seq : seq + 1;
      void navigate({ search: next, replace: same, state: (previous) => ({ ...previous, trail: { items: [id], position: 0, seqs: [nextSeq] }, fromList: false, tabPicked: false, seq: nextSeq }) });
    },
  };
};
