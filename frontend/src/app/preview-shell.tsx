// SPA の外枠（インターフェース定義『SPAを開く』）。`tab` の画面を描き、`id`・`full`・`panel` の詳細と保存待ちのパネル、`search` の全体の検索を重ねる。features の画面を組むのはここだけ
import { useQuery } from "@tanstack/react-query";
import { useRouterState } from "@tanstack/react-router";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ComponentProps, type ReactNode } from "react";

import { inertScopeOf } from "@/app/inert-scope";
import { CommentsPanel } from "@/features/comments/comments-panel/comments-panel";
import { DecisionsScreen } from "@/features/decisions/decisions/decisions-screen";
import { DetailFullscreen } from "@/features/detail/detail-fullscreen/detail-fullscreen";
import { DetailPanel } from "@/features/detail/detail-panel/detail-panel";
import { DocsScreen } from "@/features/docs/docs/docs-screen";
import { PendingEditsPanel } from "@/features/edits/pending-edits/pending-edits-panel";
import { HistoryScreen } from "@/features/history/history/history-dialog";
import { ItemAddPanel } from "@/features/detail/detail-panel/components/item-add-panel";
import { OverviewScreen } from "@/features/overview/overview/overview-screen";
import { RecordsScreen } from "@/features/records/records/records-screen";
import { SearchDialog, type FilterCandidate } from "@/features/search/search/search-dialog";
import { useSearchShortcut } from "@/features/search/search/use-search-shortcut";
import { DisplaySettingsPanel } from "@/features/settings/display-settings/display-settings-panel";
import { ClaudeMdScreen } from "@/features/settings/claude-md/claude-md-screen";
import { ClaudeMdPanel } from "@/features/settings/claude-md/claude-md-panel";
import { WorkspaceSettingsScreen } from "@/features/settings/workspace-settings/workspace-settings-screen";
import { TasksScreen } from "@/features/tasks/tasks/tasks-screen";
import { reconnectEvents } from "@/shared/adapters/events-client";
import { Icon, type IconName } from "@/shared/components/icon";
import { Topbar, type TopbarTab } from "@/shared/components/topbar";
import { AppError } from "@/shared/core/app-error";
import { anyOpenUnseen, type ReviewItem, type Thread } from "@/shared/core/comments";
import { changedKinds } from "@/shared/core/diff";
import { appliedCount, claudeMdFileOf } from "@/shared/core/claude-md";
import { isClaudeMdTarget, pendingMarkOf, SETTINGS_TARGET } from "@/shared/core/edits";
import { isEmbedded } from "@/shared/core/embedded";
import { addItemButton, claudeMdOpener, leftPanelHeading, listedItem, raisedPanelHeading } from "@/shared/core/focus-targets";
import { isListlessTab, normalizeSearch, type SearchContext, tabOfItem } from "@/shared/core/preview-search";
import { KIND_KEYS, KIND_SPECS, kindOfId, type Kind } from "@/shared/core/kinds";
import { orderedTabs } from "@/shared/core/tab-order";
import { voiceDestinationExists } from "@/shared/core/voice";
import { workspaceIdOf } from "@/shared/core/workspace-path";
import { commentsQuery, recordsQuery, threadsQuery } from "@/shared/hooks/preview-queries";
import { useClaudeMdList } from "@/shared/hooks/use-claude-md";
import { useDiffView } from "@/shared/hooks/use-diff-view";
import { useEscapeClose } from "@/shared/hooks/use-escape-close";
import { useLegacyFavoritesMigration } from "@/shared/hooks/use-favorites";
import { useFavorites } from "@/shared/hooks/use-favorites";
import { useFocusReturn } from "@/shared/hooks/use-focus-return";
import { usePreviewSearch, type VoiceTarget } from "@/shared/hooks/use-preview-search";
import { useRecordLookup } from "@/shared/hooks/use-record-lookup";
import { useRecords } from "@/shared/hooks/use-records";
import { useSessionInfo } from "@/shared/hooks/use-session-info";
import { useSessionStatus } from "@/shared/hooks/use-session-status";
import { useViewportWidth } from "@/shared/hooks/use-viewport-width";
import { useVisibleKinds } from "@/shared/hooks/use-visible-kinds";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { useConnectionStore } from "@/shared/stores/connection-store";
import { useDuplicateIdsStore, useShownDuplicateIds } from "@/shared/stores/duplicate-ids-store";
import { useFilterCandidatesStore } from "@/shared/stores/filter-candidates-store";
import { clearDisplayNotice, displayChanged, sameDisplay, useDisplayNoticeAt } from "@/shared/stores/display-notice-store";
import { clearFavoriteNotice, useFavoriteNotice } from "@/shared/stores/favorite-notice-store";
import { LEFT_PANEL_WIDTH } from "@/shared/stores/panel-width-store";
import { usePrefs, writePrefs, type DetailTab } from "@/shared/stores/prefs-store";
import { markRead, prune, useUnreadSetIds } from "@/shared/stores/read-changes-store";
import { restoreAnchor, useStale } from "@/shared/stores/refresh-hold-store";
import { useRightEntryStore } from "@/shared/stores/right-entry-store";
import { dropLegacyScreenState, dropListPages, writeScreenState } from "@/shared/stores/screen-state-store";
import { useThemeStore } from "@/shared/stores/theme-store";
import { cancelVoice, discardVoice, dismissVoiceNotice, openRestoredVoice, openVoice, restoreVoice, transcribeOrphanVoice, useVoiceNotice, useVoiceSession, voiceInputOf, type VoiceDestination, type VoiceView } from "@/shared/stores/voice-store";

import classes from "./preview-shell.module.css";

/** 概要のタブのアイコン（種類のタブは種類の定義のアイコン） */
const OVERVIEW_ICON: IconName = "home";

const isListKind = (tab: string): tab is Kind => (KIND_KEYS as readonly string[]).includes(tab);

/** 一覧の画面の引数 */
type ListScreenProps = { drawerOpen: boolean; onCloseDrawer: () => void };

/** 種類 → 一覧の画面 */
const LIST_SCREENS = {
  decisions: (props: ListScreenProps) => <DecisionsScreen {...props} />,
  tasks: (props: ListScreenProps) => <TasksScreen {...props} />,
  research: (props: ListScreenProps) => <RecordsScreen key="research" kind="research" {...props} />,
  docs: (props: ListScreenProps) => <DocsScreen key="docs" {...props} />,
  terms: (props: ListScreenProps) => <RecordsScreen key="terms" kind="terms" {...props} />,
  notes: (props: ListScreenProps) => <RecordsScreen key="notes" kind="notes" {...props} />,
  logs: (props: ListScreenProps) => <RecordsScreen key="logs" kind="logs" {...props} />,
} satisfies Record<Kind, (props: ListScreenProps) => ReactNode>;

/** CLAUDE.md のペインを開いたときのタブと全画面 */
const RULE_VIEW: ComponentProps<typeof ClaudeMdPanel>["view"] = { tab: "main", full: false };

/** 右のパネル（詳細パネル・項目の追加の入力・CLAUDE.md のペイン）を開いた左のパネル */
type RightOrigin = {
  panel: "comments" | "pending";
  /** 開いたときに押した要素 */
  element: Element | null;
  /** 開いた右のパネルを描いたか */
  shown: boolean;
  /** 閉じた後に、左のパネルの中へフォーカスを移すか */
  returns: boolean;
};

/** 左のパネルから開いた右のパネル。左のパネルが変わるか、右のパネルを閉じたら、描いている途中で戻す */
const useRightOrigin = ({ panel, rightOpen }: { panel: string | undefined; rightOpen: boolean }): { origin: RightOrigin | null; /** 開いた左のパネルを記録する。左のパネルの外から開く場合は null で記録を削除する */ markOrigin: (panel: RightOrigin["panel"] | null) => void } => {
  const [origin, setOrigin] = useState<RightOrigin | null>(null);
  const entry = useRightEntryStore((state) => state.entry);
  const [seen, setSeen] = useState({ panel, entry });
  let next = origin;
  if (panel !== seen.panel || entry !== seen.entry) {
    setSeen({ panel, entry });
    if (panel !== seen.panel) next = null;
    // 左右のパネルの外から開いた場合は、左のパネルより前に出したまま、開いた場所へフォーカスを移す
    else if (next !== null && !entry.within) next = { ...next, returns: false };
  }
  if (next !== null && rightOpen !== next.shown) next = rightOpen ? { ...next, shown: true } : null;
  if (next !== origin) setOrigin(next);
  return { origin: next, markOrigin: (from) => { setOrigin(from === null ? null : { panel: from, element: document.activeElement, shown: false, returns: true }); } };
};

/** 右のパネルを閉じた後にフォーカスを移す候補。左のパネルから開いた場合は押した要素と左のパネルの見出し、それ以外は `outside` */
const rightFocusCandidates = ({ origin, outside }: { origin: RightOrigin | null; /** 左のパネルの外から開いた場合に移す要素 */ outside: HTMLElement | null }): readonly (HTMLElement | null)[] =>
  origin === null ? [outside] : [origin.element instanceof HTMLElement ? origin.element : null, leftPanelHeading()];

/** 右のパネルを閉じた後のフォーカスの移動。詳細パネルは全画面と行き来するたびに画面から削除されるため、閉じたかを外枠で判定する */
const useRightFocusReturn = ({ id, rule, detailShown, addShown, ruleShown, origin }: { id: string | undefined; /** 右のペインの CLAUDE.md */ rule: string | undefined; detailShown: boolean; addShown: boolean; ruleShown: boolean; /** 閉じた後に中へフォーカスを移す左のパネル */ origin: RightOrigin | null }): void => {
  // 閉じる直前の値
  const last = useRef({ id, rule, origin });
  useEffect(() => {
    if (detailShown || addShown || ruleShown) last.current = { id, rule, origin };
  });
  useFocusReturn({ opened: detailShown, returnFocusTo: () => rightFocusCandidates({ origin: last.current.origin, outside: last.current.id === undefined ? null : listedItem(last.current.id) }) });
  useFocusReturn({ opened: addShown, returnFocusTo: () => rightFocusCandidates({ origin: last.current.origin, outside: addItemButton() }) });
  useFocusReturn({ opened: ruleShown, returnFocusTo: () => rightFocusCandidates({ origin: last.current.origin, outside: last.current.rule === undefined ? null : claudeMdOpener(last.current.rule) }) });
};

/** 左のパネルが、前に出した右のパネルの後ろになって操作できなくなったら、左のパネルの中にあったフォーカスを右のパネルの見出しへ移す */
const useRaisedPanelFocus = (leftInert: boolean): void => {
  useEffect(() => {
    if (!leftInert) return;
    const active = document.activeElement;
    // 中身が自分でフォーカスを移した場合は動かさない
    if (active !== null && active !== document.body && active.closest("[inert]") === null) return;
    raisedPanelHeading()?.focus({ preventScroll: true });
  }, [leftInert]);
};

/** 保存の通知を出しておくミリ秒 */
const SAVED_NOTICE_MS = 5000;

/** 「ワークスペースの既定が変わりました。」を出しておくミリ秒 */
const DISPLAY_NOTICE_MS = 6000;

const RecordsError = ({ error }: { error: Error }) => (
  <section role="alert" className={classes.loadError}>
    <h1 className={classes.loadErrorTitle}>記録を読めませんでした</h1>
    <ul className={classes.loadErrorList}>
      {error.message.split("\n").map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  </section>
);

/** 入力欄の向けた先と開く画面から、開く画面を決める */
const voiceTargetFor = ({ destination, view, ruleOf }: { destination: VoiceDestination; view: VoiceView; /** 向け先の CLAUDE.md の一覧の `id`。一覧を取得できていなければ null */ ruleOf: (target: string) => string | null }): VoiceTarget => {
  const target = "target" in destination ? destination.target : null;
  // CLAUDE.md へのコメントの入力と修正の入力は、レビュー中の書き込みの画面で録音したものを除いてペインを開く
  if (target !== null && isClaudeMdTarget(target) && (view === "panel" || view === "full")) {
    const rule = ruleOf(target);
    return rule === null ? { tab: "claude-md" } : { rule };
  }
  // 修正の入力は、録音を始めた画面（レビュー中の書き込み・スレッド・詳細）を開く
  if ("review" in destination) {
    if (view === "review") return { review: true };
    if (view === "thread") return { thread: destination.thread ?? destination.review };
    return destination.target === null ? { review: true } : { item: destination.target, full: view === "full" };
  }
  if ("thread" in destination) return { thread: destination.thread };
  if (view === "comments" || destination.target === null) return { thread: null };
  return { item: destination.target, full: view === "full" };
};

/** 録音中の「挿入」のボタンか、文字起こし中の入力欄 */
const voiceFocusTarget = (): HTMLElement | null =>
  document.querySelector<HTMLElement>('[data-focus="voice-insert"]') ?? document.querySelector('[data-focus="voice-busy"]')?.closest("form")?.querySelector("textarea") ?? null;

/** 録音中なら「挿入」、文字起こし中は入力欄へフォーカスを移す（画面を開いた後の描画を待つ） */
const focusVoiceInput = (): void => {
  const move = (): void => { voiceFocusTarget()?.focus(); };
  window.setTimeout(move, 0);
  // 全画面のモーダルは、描いた後に中の最初の要素へフォーカスを移すため、利用者が操作するまでは、移るたびに戻す
  const listening = new AbortController();
  document.addEventListener("focusin", ({ target }) => {
    if (!(target instanceof Element) || target.closest('[aria-modal="true"]') === null || target === voiceFocusTarget()) return;
    move();
  }, { signal: listening.signal });
  for (const name of ["pointerdown", "keydown"] as const) document.addEventListener(name, () => { listening.abort(); }, { capture: true, signal: listening.signal });
};

/** 「CLAUDE.md」タブの一覧を読み込めなかった場合の「再試行」へフォーカスを移す（画面を開いた後の描画を待つ） */
const focusClaudeMdRetry = (): void => {
  window.setTimeout(() => { document.querySelector<HTMLElement>('[data-focus="claude-md-retry"]')?.focus(); }, 0);
};

/** トップバーの音声入力中の表示と通知のバー。記録・スレッドを再読み込みしたら、向けた先が無くなった録音を捨てる。記録を取得し終えた最初の描画で、残っている録音を戻す（restore が真のとき） */
const useVoiceTopbar = ({ exists, restore, ruleOf, onOpenInput }: { exists: ((destination: VoiceDestination) => boolean) | null; restore: boolean; /** 向け先の CLAUDE.md の一覧の `id`。一覧を取得できていなければ null */ ruleOf: (target: string) => string | null; /** 開く画面と、詳細かCLAUDE.md を全画面で開くかを受けて、画面を開く */ onOpenInput: (opened: { target: VoiceTarget; full: boolean }) => void }) => {
  const session = useVoiceSession();
  const notice = useVoiceNotice();
  const restored = useRef(false);
  // 残っている録音を参照する間に CLAUDE.md の一覧を取得しても、最新の一覧で行き先を判定する
  const latestExists = useRef<(destination: VoiceDestination) => boolean>(() => true);
  useEffect(() => {
    if (exists === null) return;
    latestExists.current = exists;
    discardVoice(exists);
    if (!restore || restored.current) return;
    restored.current = true;
    void restoreVoice({ workspace: workspaceIdOf(), exists: (destination) => latestExists.current(destination) });
  }, [exists, restore]);
  const onOpenVoice = (): void => {
    const key = session?.key ?? notice?.key ?? null;
    if (key === null) return;
    const input = voiceInputOf(key);
    const target = input === null ? null : voiceTargetFor({ ...input, ruleOf });
    // CLAUDE.md の一覧を取得できていない: 録音と通知のバーを残してタブを開き、一覧を取得した後にもう一度押せるようにする
    if (target !== null && "tab" in target) {
      onOpenInput({ target, full: false });
      focusClaudeMdRetry();
      return;
    }
    if (notice?.kind === "restorable") openRestoredVoice();
    else if (session === null) dismissVoiceNotice();
    // 画面を移る前に要求を通知し、移ると閉じる修正の入力の文字を残させる
    openVoice(key);
    if (input !== null && target !== null) {
      onOpenInput({ target, full: input.view === "full" });
      // 詳細のコメントの入力を閉じていれば開く
      if ("item" in target || "rule" in target) writePrefs({ commentFormClosed: null });
    }
    focusVoiceInput();
  };
  const onCopyVoiceNotice = (): void => {
    if (notice?.result !== undefined) void navigator.clipboard.writeText(notice.result);
  };
  return {
    // 残っている録音・途切れた録音は音声入力中として出さない（通知のバーと入力欄で扱う）
    voice: session === null || session.phase === "restored" || session.phase === "stalled" ? null : { state: session.phase, label: session.label, elapsed: session.elapsed },
    voiceNotice: notice === null ? null : { kind: notice.kind, text: notice.text, ...(notice.result === undefined ? {} : { result: notice.result }) },
    onOpenVoice,
    onDismissVoiceNotice: dismissVoiceNotice,
    onTranscribeVoiceNotice: () => void transcribeOrphanVoice(),
    onDiscardVoiceNotice: cancelVoice,
    onCopyVoiceNotice,
  };
};

type SearchNormalizerProps = Omit<SearchContext, "index" | "sortColumns" | "tabPicked"> & { index: SearchContext["index"] | null };

/** 記録に合わない search の値を除外し、お気に入りの指定が変わったら全ての画面で保持しているページを削除する（何も描かない）。移動のたびに変わるルーターの状態を購読するため、外枠を描き直さないように分ける */
const SearchNormalizer = ({ index, pendingCount, visibleKinds, diffActive, threadIds, threadTags }: SearchNormalizerProps) => {
  const { search, tabPicked, replaceSearch } = usePreviewSearch();
  // 移動の途中は、マーカーが移った後の行、search が移る前の行の値になるため、移り終えてから確認する
  const settled = useRouterState({ select: (state) => state.status === "idle" });
  // 開いたときに確認し終えたか（開いている間に取り消して保存待ちが 0 件になっても、保存待ちのパネルは開いたまま空の状態を出す）
  const opened = useRef(false);
  // お気に入りの指定は一覧を持たない画面でも変えられるため、一覧の画面でなくここで削除する。今の画面の URL は一覧の画面が 1 ページ目に戻す
  const { first, only } = useFavorites();
  const favorites = useRef({ first, only });
  useEffect(() => {
    if (favorites.current.first !== first || favorites.current.only !== only) dropListPages(null);
    favorites.current = { first, only };
  }, [first, only]);
  // 並べ替えの列は一覧の画面が確認する
  useEffect(() => {
    if (index === null || !settled) return;
    const threadContext = threadIds === undefined || threadTags === undefined ? {} : { threadIds, threadTags };
    const next = normalizeSearch({ search, context: { index, pendingCount: opened.current ? Math.max(pendingCount, 1) : pendingCount, visibleKinds, diffActive, sortColumns: search.sort === undefined ? [] : [search.sort.replace(/^-/, "")], tabPicked, ...threadContext } });
    opened.current = true;
    if (JSON.stringify(next) !== JSON.stringify(search)) replaceSearch(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- search の中身か、タブを押して選んだマーカーが変わったときだけ確認する
  }, [index, settled, JSON.stringify(search), tabPicked, pendingCount, diffActive, JSON.stringify([threadIds, threadTags]), visibleKinds.join(",")]);
  return null;
};

// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
export const PreviewShell = () => {
  // 最初の描画の前に、端末の保存領域に残った絞り込みの条件と選んだ時点を 1 度だけ削除する
  useState(() => {
    dropLegacyScreenState();
    return true;
  });
  const { search, setTab, openItem, closeItem, openList, setDiff, setPanel, setRule, setSearch, openFromSearch, openVoiceInput } = usePreviewSearch();
  const records = useQuery(recordsQuery());
  const comments = useQuery(commentsQuery());
  const threads = useQuery(threadsQuery());
  const { index, rawIndex, edits } = useRecords();
  const record = useRecordLookup({ index, onOpenItem: (id) => { openItem({ id }); } });
  const { point } = useDiffView();
  const theme = useThemeStore((state) => state.theme);
  // 開いている一覧の画面の絞り込みの値（全体の検索の結果の先頭に出す）
  const candidateGroups = useFilterCandidatesStore((state) => state.groups);
  const applyCandidate = useFilterCandidatesStore((state) => state.apply);
  const filterCandidates: FilterCandidate[] = candidateGroups.flatMap(({ key, label, values }) => values.map(({ value, count }) => ({ key, label, value, count })));
  const setTheme = useThemeStore((state) => state.setTheme);
  const connection = useConnectionStore((state) => state.connection);
  const refreshing = useConnectionStore((state) => state.refreshing);
  // トップバーを包む要素の高さを測り、左のパネル・絞り込みのドロワーの上端の CSS 変数に書き込む
  const topbarFrame = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const frame = topbarFrame.current;
    if (frame === null) return undefined;
    const root = document.documentElement;
    const write = (): void => {
      root.style.setProperty("--topbar-height", `${String(frame.getBoundingClientRect().height)}px`);
    };
    write();
    const observer = new ResizeObserver(write);
    observer.observe(frame);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--topbar-height");
    };
  }, []);
  const adding = useEditSessionStore((state) => state.adding);
  const openAdded = useEditSessionStore((state) => state.openAdded);
  const closeAdd = useEditSessionStore((state) => state.closeAdd);
  const blocked = useEditSessionStore((state) => state.blocked);
  const saved = useEditSessionStore((state) => state.saved);
  const setSaved = useEditSessionStore((state) => state.setSaved);
  // 保存の通知は少し経ったら削除する
  useEffect(() => {
    if (saved === null) return undefined;
    const timer = window.setTimeout(() => { setSaved(null); }, SAVED_NOTICE_MS);
    return () => { window.clearTimeout(timer); };
  }, [saved, setSaved]);
  const data = records.data?.status === 200 ? records.data.data : undefined;
  // 再読み込みした記録の表示の既定が前と違えば通知する（最初に読み込んだ記録では通知しない）
  const display = data?.settings.display;
  const lastDisplay = useRef<{ value: typeof display } | null>(null);
  useEffect(() => {
    if (data === undefined) return;
    if (lastDisplay.current !== null && !sameDisplay({ a: lastDisplay.current.value, b: display })) displayChanged({ next: display, at: new Date().toISOString() });
    lastDisplay.current = { value: display };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 既定の中身が変わったときだけ比べる
  }, [data === undefined, JSON.stringify(display ?? null)]);
  const noticeAt = useDisplayNoticeAt();
  useEffect(() => {
    if (noticeAt === null) return undefined;
    const timer = window.setTimeout(clearDisplayNotice, DISPLAY_NOTICE_MS);
    return () => { window.clearTimeout(timer); };
  }, [noticeAt]);
  useLegacyFavoritesMigration();
  const favoriteNotice = useFavoriteNotice();
  const favoriteNoticeAt = favoriteNotice?.at ?? null;
  useEffect(() => {
    if (favoriteNoticeAt === null) return undefined;
    const timer = window.setTimeout(clearFavoriteNotice, DISPLAY_NOTICE_MS);
    return () => { window.clearTimeout(timer); };
  }, [favoriteNoticeAt]);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  // 左のパネルが別のパネルへ変わったら、描いている途中でドロワーを閉じる
  const [seenPanel, setSeenPanel] = useState(search.panel);
  if (search.panel !== seenPanel) {
    setSeenPanel(search.panel);
    if (search.panel !== undefined) setDrawerOpen(false);
  }
  const tab = search.tab ?? "overview";
  const listTab = !isListlessTab(tab);
  // 左のパネルを閉じる URL の書き換えは次の描画に遅れるため、左のパネルが無くなるまで描かない
  const drawerShown = drawerOpen && search.panel === undefined && listTab;
  // 配る書き出しは書き込む操作（コメント・保存待ち・音声入力）と既読を出さない
  const embedded = isEmbedded();
  const { files: claudeMdFiles, loaded: claudeMdLoaded } = useClaudeMdList();
  const shownRule = !embedded && search.id === undefined && adding === null ? search.rule : undefined;
  const ruleShown = shownRule !== undefined;
  const rightOpen = search.id !== undefined || adding !== null || ruleShown;
  const { origin: rightOrigin, markOrigin } = useRightOrigin({ panel: search.panel, rightOpen });
  // 左のパネルから開いた右のパネルは、左のパネルより前に出す
  const rightRaised = rightOpen && rightOrigin !== null && rightOrigin.panel === search.panel;
  useRightFocusReturn({
    id: search.id,
    rule: search.rule,
    detailShown: search.id !== undefined && index?.byId.has(search.id) === true,
    addShown: index !== null && adding !== null && search.id === undefined,
    ruleShown,
    origin: rightRaised && rightOrigin.returns ? rightOrigin : null,
  });
  // 詳細パネルと詳細の全画面で選んでいる項目とタブの組。詳細を閉じたら、描いている途中で戻す
  const [detailTab, setDetailTab] = useState<{ id: string; tab: DetailTab } | null>(null);
  // CLAUDE.md のペインで選んでいるタブと全画面。ペインを閉じたら、描いている途中で戻す
  const [ruleView, setRuleView] = useState<ComponentProps<typeof ClaudeMdPanel>["view"]>(RULE_VIEW);
  // 閉じたときだけ戻す（閉じた画面を開く前に選んだタブを、画面を移るまで保つ）
  const [shownRight, setShownRight] = useState({ id: search.id, rule: search.rule });
  if (search.id !== shownRight.id || search.rule !== shownRight.rule) {
    setShownRight({ id: search.id, rule: search.rule });
    if (search.id === undefined && shownRight.id !== undefined) setDetailTab(null);
    if (search.rule === undefined && shownRight.rule !== undefined) setRuleView(RULE_VIEW);
  }
  // 詳細パネルがグレーアウトの下にならない間（左のパネルから開いたか、コメントの一覧をピン止めしている）は、左のパネルと重なり順を競う
  const prefs = usePrefs();
  const commentsPinned = prefs.commentsPinned === true;
  const detailOverlapsLeft = rightRaised || (search.panel === "comments" && commentsPinned);
  useEscapeClose({ raised: rightRaised, overlapsLeft: detailOverlapsLeft, ruleShown });
  const narrow = useViewportWidth() < LEFT_PANEL_WIDTH.resizableFrom;
  const inertScope = inertScopeOf({
    narrow,
    left: search.panel === undefined ? "none" : search.panel === "comments" && commentsPinned ? "pinned" : "open",
    drawer: drawerShown,
    right: rightOpen,
    raised: rightRaised,
  });
  useRaisedPanelFocus(inertScope.left);
  /** 向け先の CLAUDE.md の一覧の `id`。一覧に無ければ null */
  const ruleOf = (target: string): string | null => claudeMdFileOf({ files: claudeMdFiles, target })?.id ?? null;
  const openItemFromComments = (id: string): void => {
    // CLAUDE.md へ向けたスレッド・コメントの向けた先は、CLAUDE.md のペインを開く
    const rule = ruleOf(id);
    if (rule === null && isClaudeMdTarget(id)) return;
    markOrigin("comments");
    if (rule !== null) {
      openRule(rule);
      return;
    }
    openItem({ id, within: true });
  };
  // 変更の検知が通知した重なった ID（閉じた集まりと同じ間は空）
  const duplicateIds = useShownDuplicateIds().map((id) => {
    const kind = kindOfId(id);
    return { id, kind: kind === null ? "" : KIND_SPECS[kind].label };
  });
  // MindStella のセッションの状態のバー（配る書き出しでは取得しない）
  const session = useSessionStatus();
  // セッションの状態のアイコンと情報（最初の取得の結果が出るまでと、配る書き出しでは undefined）
  const sessionInfo = useSessionInfo({ offline: connection === "offline" });
  const visible = useVisibleKinds();
  const pendingCount = edits.length;
  const diffActive = point !== null;
  // 変更履歴の既読（ワークスペースごと）。記録を参照するたびに、記録に無いまとまりを既読から削除する
  const workspaceId = workspaceIdOf();
  const setIds = useMemo(() => rawIndex?.data.changes.sets.map((set) => set.id) ?? [], [rawIndex]);
  const unreadSetIds = useUnreadSetIds({ workspace: workspaceId, setIds });
  useEffect(() => {
    if (rawIndex !== null && !embedded) prune({ workspace: workspaceId, ids: setIds });
  }, [rawIndex, embedded, workspaceId, setIds]);
  // 差分の表示の間、変更を持つ種類のタブに点を付ける
  const markedKinds = changedKinds(point);
  const threadList = threads.data?.status === 200 ? (threads.data.data.threads as unknown as Thread[]) : null;
  const reviewItems = comments.data?.status === 200 ? ((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? []) : null;
  // 録っている入力の向けた先があるか（記録・スレッド・レビュー中を再読み込みしたら作り直す）
  const voiceExists = useMemo(() => {
    if (index === null || threads.data?.status !== 200 || comments.data?.status !== 200) return null;
    const threadIds = new Set([...(threads.data.data.threads as unknown as Thread[]).map((thread) => thread.id), ...((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? []).map((item) => item.id)]);
    const claudeMdTargets = claudeMdLoaded ? new Set(claudeMdFiles.map((file) => file.target)) : null;
    return voiceDestinationExists({ itemIds: new Set(index.byId.keys()), claudeMdTargets, threadIds });
  }, [index, threads.data, comments.data, claudeMdFiles, claudeMdLoaded]);
  // 録音していた入力欄の画面を開く。詳細とCLAUDE.md は「コメント」のタブを選ぶ
  const openVoiceScreen = ({ target, full }: { target: VoiceTarget; full: boolean }): void => {
    if ("item" in target) setDetailTab({ id: target.item, tab: "comments" });
    if ("rule" in target) {
      closeAdd();
      setRuleView({ tab: "comments", full });
    }
    openVoiceInput(target);
  };
  const voiceTopbar = useVoiceTopbar({ exists: voiceExists, restore: !isEmbedded(), ruleOf, onOpenInput: openVoiceScreen });
  // 反映を保留している間はトップバーの下にバーを出し、バーを出した後と削除した後に入力欄の位置を戻す
  const stale = useStale();
  useLayoutEffect(restoreAnchor, [stale]);
  // スレッドとレビュー中の書き込みを読み込む前は、`thread`・`ttag` を除外しない
  const threadContext = threadList === null || reviewItems === null ? {} : { threadIds: [...threadList.map((thread) => thread.id), ...reviewItems.filter((item) => item.thread === null).map((item) => item.id)], threadTags: [...new Set(threadList.flatMap((thread) => thread.tags))] };
  // 資料のタブはワークスペースで作った資料、「外部」タブは外部の資料の件数を出す
  const externalCount = data === undefined ? undefined : data.docs.filter((item) => item["external"] !== undefined).length;
  const countOf = (kind: Kind): { count?: number } => (data === undefined ? {} : { count: kind === "docs" ? data.docs.length - (externalCount ?? 0) : data[kind].length });
  // CLAUDE.md のどれかに保存待ちの編集があれば、タブにマーカーを出す。書き込めない編集があればそれを優先する
  const blockedIds = new Set(blocked.map((entry) => entry.id));
  const claudeMdMarks = edits.filter((edit) => isClaudeMdTarget(edit.target)).map((edit) => pendingMarkOf({ edits, blocked: blockedIds, target: edit.target }));
  const claudeMdPending = claudeMdMarks.includes("blocked") ? "blocked" : (claudeMdMarks[0] ?? null);
  const tabs: TopbarTab[] = [
    { key: "overview", label: "概要", icon: OVERVIEW_ICON },
    ...orderedTabs(prefs.tabOrder).flatMap((key): TopbarTab[] => {
      // 「外部」タブは、資料を隠したときに一緒に隠す
      if (key === "external") return visible.has("docs") ? [{ key, label: "外部", icon: "link", ...(externalCount === undefined ? {} : { count: externalCount }) }] : [];
      // 「CLAUDE.md」タブは記録の種類ではないため、表示する種類の設定によらず出す。配る書き出しには出さない
      if (key === "claude-md") return embedded ? [] : [{ key, label: "CLAUDE.md", icon: "rule", ...(claudeMdLoaded ? { count: appliedCount(claudeMdFiles) } : {}), pending: claudeMdPending }];
      return visible.has(key) ? [{ key, label: KIND_SPECS[key].label, icon: KIND_SPECS[key].view.icon, ...countOf(key), marked: markedKinds.has(key) }] : [];
    }),
  ];
  // 右のペインは詳細・項目追加・CLAUDE.md のうち 1 つだけ。CLAUDE.md を開くときは項目追加を閉じる
  const openRule = (rule: string): void => {
    closeAdd();
    setRuleView(RULE_VIEW);
    setRule({ rule });
  };
  useSearchShortcut({ open: search.search !== undefined, onOpen: () => { setSearch({ search: "1" }); } });
  const reachable = !(records.error !== null && !(records.error instanceof AppError));
  const closeDrawer = (): void => {
    setDrawerOpen(false);
  };
  // 左のパネルとドロワーは同時に開かない
  const toggleDrawer = (): void => {
    if (!drawerShown && search.panel !== undefined) setPanel(undefined);
    setDrawerOpen(!drawerShown);
  };
  const screen = () => {
    if (data === undefined) return null;
    if (tab === "overview") return <OverviewScreen />;
    if (tab === "settings") return <WorkspaceSettingsScreen />;
    if (tab === "claude-md") {
      return embedded ? <OverviewScreen /> : (
        <main id="main" className={classes.main}>
          <h1 className={classes.heading}>CLAUDE.md</h1>
          <ClaudeMdScreen selectedId={shownRule ?? null} onOpen={(id) => { markOrigin(null); openRule(id); }} />
        </main>
      );
    }
    const external = tab === "external";
    const list = external ? <DocsScreen key="external" drawerOpen={drawerShown} onCloseDrawer={closeDrawer} scope="external" /> : isListKind(tab) ? LIST_SCREENS[tab]({ drawerOpen: drawerShown, onCloseDrawer: closeDrawer }) : null;
    return (
      <main id="main" className={classes.main}>
        <h1 className={classes.heading} inert={drawerShown}>{external ? "外部" : isListKind(tab) ? KIND_SPECS[tab].label : ""}</h1>
        {list}
      </main>
    );
  };
  return (
    <div className={classes.shell}>
      <SearchNormalizer index={index} pendingCount={pendingCount} visibleKinds={[...visible]} diffActive={diffActive} {...threadContext} />
      <div ref={topbarFrame} inert={inertScope.topbar}>
        <Topbar
          title={data?.settings.summary ?? ""}
          tabs={tabs}
          current={tab}
          theme={theme}
          connection={connection === "offline" || !reachable ? "offline" : "online"}
          readAt={data?.built_at ?? null}
          diffPoint={point === null ? null : { name: point.name, sub: point.sub }}
          historyUnread={embedded ? 0 : unreadSetIds.length}
          comments={!embedded}
          commentCount={comments.data?.status === 200 ? comments.data.data.items.length : 0}
          commentsOpen={search.panel === "comments"}
          commentsUnread={threadList !== null && anyOpenUnseen(threadList)}
          settingsOpen={search.panel === "display"}
          filter={listTab}
          filterCount={Object.keys(search.f).length}
          filterOpen={drawerShown}
          pending={!diffActive && !embedded}
          pendingCount={pendingCount}
          pendingOpen={search.panel === "pending"}
          pendingBlocked={blocked.length > 0}
          {...(embedded ? {} : voiceTopbar)}
          stale={stale}
          refreshing={refreshing}
          {...(embedded ? {} : { onRefresh: reconnectEvents })}
          duplicateIds={duplicateIds}
          {...(sessionInfo === undefined ? {} : { session: sessionInfo })}
          {...(embedded ? {} : { sessionStatus: session.status, onRestartSession: session.restart, onReopenWorkspace: session.reopen, onCloseSessionWarning: session.closeWarning })}
          onOpenDuplicate={(id) => { openItem({ id }); }}
          onCloseDuplicate={() => { useDuplicateIdsStore.getState().dismiss(); }}
          onNavigate={setTab}
          onOpenSearch={() => { setSearch({ search: "1" }); }}
          onThemeChange={setTheme}
          onOpenHistory={() => { setHistoryOpen(true); }}
          onToggleComments={() => { setPanel(search.panel === "comments" ? undefined : "comments"); }}
          onToggleSettings={() => { setPanel(search.panel === "display" ? undefined : "display"); }}
          onToggleFilter={toggleDrawer}
          onTogglePending={() => { setPanel(search.panel === "pending" ? undefined : "pending"); }}
        />
      </div>
      <div className={classes.body}>
        <div className={classes.screen} inert={inertScope.screen}>
          {data === undefined && records.error instanceof AppError ? (
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- キーボードでスクロールできるようにする
            <main id="main" tabIndex={0} aria-label="記録の読み込みの失敗" className={classes.errorMain}>
              <div>
                <RecordsError error={records.error} />
              </div>
            </main>
          ) : null}
          {screen()}
        </div>
        {index !== null && search.id !== undefined && search.full === undefined ? <DetailPanel id={search.id} index={index} raised={rightRaised} overlapsLeft={detailOverlapsLeft} inert={inertScope.right} selection={detailTab} onSelectTab={setDetailTab} /> : null}
        {shownRule !== undefined ? <ClaudeMdPanel key={shownRule} id={shownRule} onClose={() => { setRule({ rule: null }); }} raised={rightRaised} inert={inertScope.right} view={ruleView} onView={setRuleView} /> : null}
        {index !== null && adding !== null && search.id === undefined ? <ItemAddPanel key={adding.target ?? adding.kind} kind={adding.kind} target={adding.target} index={index} edits={edits} raised={rightRaised} overlapsLeft={detailOverlapsLeft} inert={inertScope.right} /> : null}
      </div>
      {index !== null && search.id !== undefined && search.full !== undefined ? <DetailFullscreen id={search.id} index={index} selection={detailTab} onSelectTab={setDetailTab} /> : null}
      {rawIndex !== null && search.panel === "pending" ? (
        <PendingEditsPanel
          edits={edits}
          index={rawIndex}
          lookup={record.lookup}
          inert={inertScope.left}
          onClose={() => { setPanel(undefined); }}
          onOpen={(target) => {
            const added = edits.find((edit) => edit.op === "item-add" && edit.target === target);
            // 設定の画面は本文の区画を置き換えるので、保存待ちのパネルを閉じて開く（溜めた編集は残る）
            if (target === SETTINGS_TARGET) openList({ tab: "settings", patch: {} });
            else if (isClaudeMdTarget(target)) {
              closeAdd();
              setRule({ rule: ruleOf(target), closePanel: true });
            }
            else if (added === undefined) {
              markOrigin("pending");
              closeAdd();
              openItem({ id: target, within: true });
            } else {
              markOrigin("pending");
              // 追加の入力は、詳細パネルを開いている間は描かれないため、先に閉じる
              closeItem();
              useRightEntryStore.getState().enter(true);
              openAdded({ kind: added.key as Kind, target });
            }
          }}
        />
      ) : null}
      {search.panel === "comments" ? <CommentsPanel onOpenItem={openItemFromComments} onOpenChangeSet={setDiff} detailRaised={rightRaised} inert={inertScope.left} /> : null}
      {search.panel === "display" ? <DisplaySettingsPanel /> : null}
      {index !== null && search.search !== undefined ? (
        <SearchDialog
          index={index}
          lookup={record.lookup}
          query={search.q ?? ""}
          onQueryChange={(q) => { setSearch({ q: q === "" ? undefined : q }); }}
          onOpen={(id) => {
            const entry = index.byId.get(id);
            if (entry === undefined) return;
            // 外部の資料は「外部」タブで開く。表示しない種類は概要で開く
            openFromSearch({ tab: visible.has(entry.kind) ? tabOfItem(entry) : undefined, id });
          }}
          onClose={() => { setSearch({ search: undefined, q: undefined }); }}
          {...(applyCandidate === null ? {} : { filterCandidates, onApplyFilter: applyCandidate })}
        />
      ) : null}
      {saved === null ? null : (
        <p role="status" className={classes.status}>
          <Icon name="check" className={classes.icon} />
          {`${String(saved)} 件を保存しました。`}
        </p>
      )}
      {noticeAt === null ? null : (
        <p role="status" className={classes.status}>
          <Icon name="sliders" className={classes.icon} />
          ワークスペースの既定が変わりました。
        </p>
      )}
      {favoriteNotice === null ? null : (
        <p role="alert" className={classes.alert}>
          <Icon name="alert" className={classes.icon} />
          {favoriteNotice.text}
        </p>
      )}
      {historyOpen && rawIndex !== null ? (
        <HistoryScreen
          changes={rawIndex.data.changes}
          point={point}
          {...(embedded ? {} : { unreadSetIds, onMarkAllRead: () => { markRead({ workspace: workspaceId, ids: setIds }); } })}
          onSelect={(sel) => {
            writeScreenState({ diffSel: sel === "" ? null : sel });
            setDiff(sel === "" ? undefined : sel);
            setHistoryOpen(false);
          }}
          onClose={() => { setHistoryOpen(false); }}
        />
      ) : null}
    </div>
  );
};
