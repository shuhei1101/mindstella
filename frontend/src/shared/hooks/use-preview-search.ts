// search の読み書き。履歴に追加するかをインターフェース定義『SPAを開く』の制約「履歴」のとおりに分ける
import { getRouteApi, useRouter, useRouterState, type HistoryState } from "@tanstack/react-router";

import { claudeMdTarget } from "@/shared/core/claude-md";
import type { PreviewSearch, PreviewTab } from "@/shared/core/preview-search";
import { useListOrderStore } from "@/shared/stores/list-order-store";
import { useRightEntryStore } from "@/shared/stores/right-entry-store";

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

/** 音声入力の入力欄の画面（詳細パネル・詳細の全画面の項目か、CLAUDE.md のペインか、コメントの一覧のスレッドか新規スレッド） */
export type VoiceTarget = { item: string; full: boolean } | { rule: string } | { thread: string | null } | { review: true };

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
  /** 一覧の並びの前後の項目を開く（履歴に追加する）。`within` は `openItem` と同じ */
  openSibling: (target: { id: string; within?: boolean }) => void;
  /** 詳細の履歴の 1 つ前・後の項目へ戻る・進む（間の絞り込み・並べ替えの履歴を飛ばし、今の条件と画面を残す） */
  backItem: () => void;
  forwardItem: () => void;
  /** 右のペインの詳細と CLAUDE.md を閉じる（置き換える） */
  closeItem: () => void;
  /** タブを押して画面を移る（置き換える）。`id`・`diff` を残し、`view`・`f.{列}`・`sort` を除外し、タブを押して選んだマーカーを付ける */
  setTab: (tab: PreviewTab) => void;
  /** 一覧で場所を表示する。画面が今と違えば `setTab` と同じく移り（置き換える）、同じなら search を変えない */
  locateItem: (tab: PreviewTab) => void;
  setView: (view: PreviewSearch["view"]) => void;
  setFull: (full: boolean) => void;
  setHeading: (h: string | undefined) => void;
  /** 絞り込みの条件を書き換える（置き換える）。`tagmatch` を指定すると組み合わせ方も同じ移動で書き換える */
  setFilters: (input: { filters: Record<string, string>; tagmatch?: PreviewSearch["tagmatch"] }) => void;
  /** 絞り込みの条件を変えて履歴に追加する */
  pushFilters: (f: Record<string, string>) => void;
  /** タグの組み合わせ方を書き換える（置き換える）。`all` は `tagmatch` を除外する */
  setTagMatch: (tagmatch: PreviewSearch["tagmatch"]) => void;
  /** タグの条件の式 `tx` を書き換えて履歴に追加する（タグを押して絞り込むとき） */
  pushTagExpr: (tx: string) => void;
  /** タグの条件（`f.tags`・`tagmatch`・`tx`）をまとめて書き換える（置き換える） */
  setTagCondition: (patch: { f: Record<string, string>; tagmatch: PreviewSearch["tagmatch"]; tx: string | undefined }) => void;
  /** タグの条件（`f.tags`・`tagmatch`・`tx`）をまとめて書き換えて履歴に追加する（ドロワーで変えるとき） */
  pushTagCondition: (patch: { f: Record<string, string>; tagmatch: PreviewSearch["tagmatch"]; tx: string | undefined }) => void;
  /** タグの組み合わせ方を書き換えて履歴に追加する（ドロワーで変えるとき）。`all` は `tagmatch` を除外する */
  pushTagMatch: (tagmatch: PreviewSearch["tagmatch"]) => void;
  /** 表の並べ替えを変えて履歴に追加する。`replace` を引き渡すと置き換える（列が無くなった並びの解除・初期設定に戻すとき） */
  setSort: (input: { sort: string | undefined; replace?: boolean }) => void;
  setDiff: (diff: string | undefined) => void;
  /** 左のパネルを開閉する（置き換える）。コメントの一覧でないときは `thread`・`review`・`tstatus`・`ttag` を除外する */
  setPanel: (panel: PreviewSearch["panel"]) => void;
  /** 右のペインの CLAUDE.md を開閉する。`rule` を引き渡すとそのファイルを開き（履歴に追加する）、null で閉じる（置き換える）。開くときは詳細を閉じ、`closePanel` を引き渡すと左のパネルも閉じる */
  setRule: (input: { rule: string | null; closePanel?: boolean }) => void;
  /** コメントの一覧の中の画面と絞り込みを移る（置き換える） */
  setComments: (patch: Pick<Patch, "thread" | "review" | "tstatus" | "ttag">) => void;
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
  /** 全体の検索の結果の項目を、その種類の画面（`undefined` は概要）で開く。画面が今と違えば履歴に追加し、同じなら置き換える。`diff` と左のパネルを残し、ほかの値を除外する */
  openFromSearch: (input: { tab: PreviewTab | undefined; id: string }) => void;
};

export const usePreviewSearch = (): PreviewSearchApi => {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  const router = useRouter();
  const location = useRouterState({ select: (state) => state.location.state });
  const seq = location.seq ?? 0;
  // 詳細の履歴を持たない行（URL を直接開いた）は、開いている項目か CLAUDE.md だけの履歴にする
  const opened = search.id ?? (search.rule === undefined ? undefined : claudeMdTarget(search.rule));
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
  // 詳細の履歴の位置を `delta` だけ動かし、移った後に今の画面と絞り込み・並べ替えで置き換える。タブを押して選んだ画面を残すため、今の行のマーカーも引き渡す
  const goItem = (position: number): void => {
    const target = trail.seqs?.[position];
    if (target === undefined) return;
    const delta = target - seq;
    if (delta === 0) return;
    const keep: Patch = { tab: search.tab, view: search.view, f: search.f, tagmatch: search.tagmatch, tx: search.tx, sort: search.sort };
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
  const openItem = ({ id, fromList, within }: { id: string; fromList?: boolean; within?: boolean }): void => {
    enter(within === true);
    // 描かれないまま残る依頼を終える（続けて移る側は、この後に依頼し直す）
    useListOrderStore.getState().finishLocate();
    pushTrail({ entry: id, patch: { id, full: search.full, h: undefined, rule: undefined }, fromList: fromList === true });
  };
  return {
    search,
    canBack: trail.position > 0,
    canForward: trail.position < trail.items.length - 1,
    fromList: location.fromList === true,
    tabPicked,
    openItem,
    openSibling: ({ id, within = false }) => {
      openItem({ id, fromList: true, within });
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
        search: (previous) => ({ ...previous, tab, view: undefined, f: {}, sort: undefined, tagmatch: undefined, tx: undefined }),
        replace: true,
        state: (previous) => ({ ...keepTrail(true)(previous), tabPicked: true }),
      });
    },
    locateItem: (tab) => {
      const patch: Patch = tab === (search.tab ?? "overview") ? {} : { tab, view: undefined, f: {}, sort: undefined, tagmatch: undefined, tx: undefined };
      void navigate({ search: (previous) => ({ ...previous, ...patch }), replace: true, state: (previous) => ({ ...keepTrail(true)(previous), fromList: true }) });
    },
    setView: (view) => {
      apply({ patch: { view }, replace: true });
    },
    setFull: (full) => {
      apply({ patch: { full: full ? "1" : undefined }, replace: true });
    },
    setHeading: (h) => {
      apply({ patch: { h }, replace: true });
    },
    setFilters: ({ filters, ...tagCondition }) => {
      apply({ patch: { f: filters, ...tagCondition }, replace: true });
    },
    pushFilters: (f) => {
      apply({ patch: { f }, replace: false });
    },
    pushTagExpr: (tx) => {
      apply({ patch: { tx }, replace: false });
    },
    setTagCondition: (patch) => {
      apply({ patch, replace: true });
    },
    setTagMatch: (tagmatch) => {
      apply({ patch: { tagmatch }, replace: true });
    },
    pushTagCondition: (patch) => {
      apply({ patch, replace: false });
    },
    pushTagMatch: (tagmatch) => {
      apply({ patch: { tagmatch }, replace: false });
    },
    setSort: ({ sort, replace }) => {
      apply({ patch: { sort }, replace: replace === true });
    },
    setDiff: (diff) => {
      apply({ patch: { diff }, replace: true });
    },
    setPanel: (panel) => {
      apply({ patch: panel === "comments" ? { panel } : { panel, thread: undefined, review: undefined, tstatus: undefined, ttag: undefined }, replace: true });
    },
    setRule: ({ rule, closePanel }) => {
      if (rule === null) {
        apply({ patch: { rule: undefined }, replace: true });
        return;
      }
      const panel: Patch = closePanel === true ? { panel: undefined, thread: undefined, review: undefined, tstatus: undefined, ttag: undefined } : {};
      // 開いているファイルをもう一度選んでも、履歴に追加しない
      if (rule === search.rule && search.id === undefined) {
        apply({ patch: panel, replace: true });
        return;
      }
      pushTrail({ entry: claudeMdTarget(rule), patch: { ...panel, rule, id: undefined, full: undefined, h: undefined }, fromList: false });
    },
    setComments: (patch) => {
      apply({ patch, replace: true });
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
      if ("rule" in target) {
        const closed: Patch = { panel: undefined, thread: undefined, review: undefined, tstatus: undefined, ttag: undefined };
        // ペインを開いていれば左のパネルだけを閉じ、開いていなければ詳細を閉じて履歴に追加する
        if (search.rule === target.rule && search.id === undefined) apply({ patch: closed, replace: true });
        else pushTrail({ entry: claudeMdTarget(target.rule), patch: { ...closed, rule: target.rule, id: undefined, full: undefined, h: undefined }, fromList: false });
        return;
      }
      const full = target.full ? "1" : undefined;
      if (search.id === target.item && search.full === full) {
        apply({ patch: { panel: undefined, thread: undefined, review: undefined, tstatus: undefined, ttag: undefined }, replace: true });
        return;
      }
      enter(false);
      const items = [...trail.items.slice(0, trail.position + 1), target.item];
      void navigate({ search: (previous) => ({ ...previous, id: target.item, full, h: undefined, rule: undefined, panel: undefined, thread: undefined, review: undefined, tstatus: undefined, ttag: undefined }), state: (previous) => ({ ...previous, trail: { items, position: trail.position + 1, seqs: [...(trail.seqs ?? []).slice(0, trail.position + 1), seq + 1] }, fromList: false, tabPicked: false, seq: seq + 1 }) });
    },
    openFromSearch: ({ tab, id }) => {
      enter(false);
      const { diff, panel, thread, review, tstatus, ttag } = search;
      const next: PreviewSearch = { f: {}, tab, id, diff, panel, thread, review, tstatus, ttag };
      const same = (tab ?? "overview") === (search.tab ?? "overview");
      const nextSeq = same ? seq : seq + 1;
      void navigate({ search: next, replace: same, state: (previous) => ({ ...previous, trail: { items: [id], position: 0, seqs: [nextSeq] }, fromList: false, tabPicked: false, seq: nextSeq }) });
    },
  };
};
