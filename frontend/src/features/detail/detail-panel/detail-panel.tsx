// 詳細パネル（画面設計『詳細パネル.tsx』）。項目 1 件の中身を本文の右に出し、差分の表示の間は前後の差分を出す
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { DetailEditor, type EditChange } from "@/features/detail/detail-panel/components/detail-editor";
import { DetailHeader, type HeaderLocate } from "@/features/detail/detail-panel/components/detail-header";
import { BodyView } from "@/features/detail/detail-panel/components/body-view";
import { DetailSupplements } from "@/features/detail/detail-panel/components/detail-supplements";
import { ExternalDocInfo } from "@/features/detail/detail-panel/components/external-doc-info";
import type { BodyDiffView } from "@/shared/components/body-diff-view-switch";
import { DetailComments, DetailReviewComments } from "@/features/detail/detail-panel/components/detail-comments";
import { DiffDeadlineContext, KeyDiff, keyDiffs, nextDiffDeadline, valueText, type KeyDiffs } from "@/features/detail/detail-panel/components/key-diff";
import { OptionList, type OptionChoice } from "@/features/detail/detail-panel/components/option-list";
import { RelatedList } from "@/features/detail/detail-panel/components/related-list";
import { ValueLinksContext, ValueText, type ValueLinks } from "@/features/detail/detail-panel/components/value-text";
import { DiagramViewer, type DiagramViewerProps } from "@/features/detail/diagram-viewer/diagram-viewer";
import { DiffMark } from "@/shared/components/diff-mark";
import { clampWidth, PanelResizer } from "@/shared/components/panel-resizer";
import { DiffMinimap } from "@/shared/components/diff-minimap";
import { Icon, StatusMark } from "@/shared/components/icon";
import { TagList } from "@/shared/components/tag-list";
import { WithdrawnBadge } from "@/shared/components/withdrawn-badge";
import { LINE_ATTR, VALUE_KEY_ATTR } from "@/shared/core/body-links";
import { HTML_BODY_ATTR } from "@/shared/core/body-render";
import { buildVersions, type DiffPoint, type VersionPair } from "@/shared/core/diff";
import { pendingMarkOf, type BlockedEdit, type PendingMarkKind } from "@/shared/core/edits";
import { BODY_VIEW_DEFAULT, type BodyView as BodyDisplay } from "@/shared/core/markdown-decorate";
import { KIND_SPECS, kindOfId, statusesWith, type Kind } from "@/shared/core/kinds";
import { bodyTextOf, tagNames, type Item, type RecordIndex, refsOf, relatedItems, type Tag } from "@/shared/core/records";
import { watchFonts } from "@/shared/core/font-load";
import { applyHighlight } from "@/shared/core/term-tips";
import { AppError } from "@/shared/core/app-error";
import { choiceOf, pendingCommentCounts, type ReviewItem, type Thread } from "@/shared/core/comments";
import { commentsQuery, externalCommitCheckQuery, recordsQuery, threadsQuery } from "@/shared/hooks/preview-queries";
import { useAddComment, useRemoveComment, useUpdateComment } from "@/shared/hooks/use-comments";
import { useDiffView } from "@/shared/hooks/use-diff-view";
import { useAddEdit, useCancelEdit } from "@/shared/hooks/use-edits";
import { useEscapeLayer } from "@/shared/hooks/use-escape-close";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { tabOfItem } from "@/shared/core/preview-search";
import { useVisibleKinds } from "@/shared/hooks/use-visible-kinds";
import { useRecords } from "@/shared/hooks/use-records";
import { useViewportWidth } from "@/shared/hooks/use-viewport-width";
import { useScreenFilters } from "@/shared/hooks/use-screen-filters";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { currentDetailWidth, DETAIL_PANEL_WIDTH, detailPanelMax, usePanelWidthStore } from "@/shared/stores/panel-width-store";
import { useLocationHighlight } from "@/shared/stores/location-highlight-store";
import { readBodyScroll, usePrefs, writeBodyScroll, type DetailTab } from "@/shared/stores/prefs-store";
import { isEmbedded } from "@/shared/core/embedded";
import { useThreadLinks } from "@/shared/hooks/use-thread-links";
import { useRecordLookup } from "@/shared/hooks/use-record-lookup";
import { RecordText } from "@/shared/components/record-text";
import type { SiblingNavProps } from "@/shared/components/sibling-nav";
import { pageTurnOf, siblingOf, useListOrderStore } from "@/shared/stores/list-order-store";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";

import classes from "./detail-panel.module.css";

const NOTE_TRIMMED = "このまとまりの前後を組み立てられません。保持する回数を超えた古い変更履歴は消えています。今の内容を出しています。";

/** 差分の表示で開いた項目の内容 */
type DetailDiff = { point: DiffPoint; kind: "new" | "changed"; versions: VersionPair | null; keys: KeyDiffs | null; shown: Item; body: string | undefined };

const resolveDiff = ({ id, index, diff }: { id: string; index: RecordIndex; diff: DiffPoint | null }): DetailDiff | null => {
  const entry = index.byId.get(id);
  if (diff === null || entry === undefined) return null;
  const { item } = entry;
  const body = bodyTextOf({ data: index.data, item });
  if (diff.added.has(id)) return { point: diff, kind: "new", versions: null, keys: null, shown: item, body };
  if (!diff.changed.has(id)) return null;
  const versions = buildVersions({ item, body: body ?? "", point: diff });
  if (versions.before === null || versions.trimmed) return { point: diff, kind: "changed", versions, keys: null, shown: item, body };
  return { point: diff, kind: "changed", versions, keys: keyDiffs({ before: versions.before, after: versions.after }), shown: versions.after, body: versions.afterBody };
};

const Section = ({ label, children }: { label: string; children: ReactNode }) => (
  <section className={classes.section}>
    <h3 className={classes.heading}>{label}</h3>
    {children}
  </section>
);

const Status = ({ value }: { value: unknown }) =>
  typeof value === "string" ? (
    <span className={classes.label}>
      <StatusMark status={value} />
      {value}
    </span>
  ) : null;

/** キーの値。変わっていれば前の値と今の値を並べる */
const KeyValue = ({ name, value, keys, top }: { name: string; value: string | undefined; keys: KeyDiffs | null; top?: boolean }) =>
  keys?.has(name) === true ? <KeyDiff was={valueText(keys.left[name])} now={valueText(keys.right[name])} /> : top === true ? <ValueText value={value} commentKey={name} /> : <>{value}</>;

const Labelled = ({ label, name, value, keys }: { label: string; name: string; value: string | undefined; keys: KeyDiffs | null }) => {
  if ((value === undefined || value === "") && keys?.has(name) !== true) return null;
  return (
    <div data-key={name} className={classes.answer}>
      <b className={classes.answerLabel}>{label}</b>
      <KeyValue name={name} value={value} keys={keys} top />
    </div>
  );
};

const Meta = ({ item, keys, onSelectTag }: { item: Item; keys: KeyDiffs | null; onSelectTag?: ((name: string) => void) | undefined }) => {
  const rows: [string, string, string | undefined][] = [
    ["種類", "task_type", item.task_type],
    ["種類", "doc_type", item.doc_type],
    ["日付", "date", item.date],
    ["更新日", "updated", item.updated],
  ];
  const tagsChanged = keys?.has("tags") === true;
  return (
    <dl className={classes.meta}>
      {rows
        .filter(([, name, value]) => (value !== undefined && value !== "") || keys?.has(name) === true)
        .map(([label, name, value]) => (
          <div key={name} className={classes.metaRow}>
            <dt className={classes.term}>{label}</dt>
            <dd>
              <KeyValue name={name} value={value} keys={keys} />
            </dd>
          </div>
        ))}
      {(item.tags ?? []).length > 0 || tagsChanged ? (
        <div className={classes.metaRow}>
          <dt className={classes.term}>タグ</dt>
          <dd className={classes.value}>{tagsChanged ? <KeyDiff was={tagNames(keys.left["tags"] as Tag[] | undefined).join("、")} now={tagNames(keys.right["tags"] as Tag[] | undefined).join("、")} /> : <TagList values={item.tags} onSelect={onSelectTag} />}</dd>
        </div>
      ) : null}
    </dl>
  );
};

/** セクションの折りたたみをオフにした本文の見せ方。描くたびに同じ値を指定し、設定が変わったときのみ本文を描き直す */
const BODY_VIEW_FOLD_OFF: BodyDisplay = { fold: false };

export type DetailContentProps = {
  id: string;
  index: RecordIndex;
  full: boolean;
  onClose: () => void;
  onTitle?: (id: string) => string;
  sibling?: SiblingNavProps | null | undefined;
  /** 選んでいる項目とタブの組。項目が違うときは本文のタブを選ぶ */
  selection: { id: string; tab: DetailTab } | null;
  onSelectTab: (selection: { id: string; tab: DetailTab }) => void;
};

/** 案を選べる検討事項の状態 */
const CHOOSABLE_STATUSES = new Set(statusesWith({ kind: "decisions", role: "choosable" }));

/** 案を採用して決めた検討事項の状態 */
const ADOPTED_STATUSES = new Set(statusesWith({ kind: "decisions", role: "adopted" }));

/** 送信が届かないときの理由（コメントの入力の送信の失敗と同じ出し方） */
const CHOICE_UNREACHABLE = "サーバーが止まっています。再起動してから選んでください。";

/** 検討事項の案の一覧に、レビュー中の案の選択か記録の利用者の選択を出し、選ぶ・選び直す・取り消すを溜める。差分の表示の間は比べている時点の値を並べたまま、今の案（`current`）にある記号のカードでだけ選ばせる */
const ChoosableOptions = ({ id, item, previous, current, decided, previousDecided }: { id: string; item: Item; previous: Item["options"] | null; current: Item["options"]; decided: boolean; previousDecided: boolean }) => {
  const comments = useQuery(commentsQuery());
  const add = useAddComment();
  const update = useUpdateComment();
  const remove = useRemoveComment();
  const [error, setError] = useState<string | null>(null);
  const items = comments.data?.status === 200 ? ((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? []) : [];
  const pending = choiceOf({ items, target: id });
  const userChoice = (item as { user_choice?: { key: string } }).user_choice;
  const choice: OptionChoice | null = pending?.choice != null ? { key: pending.choice.key, sent: false } : userChoice === undefined ? null : { key: userChoice.key, sent: true };
  const failed = (reason: unknown): void => {
    setError(reason instanceof AppError ? reason.message : CHOICE_UNREACHABLE);
  };
  const choose = ({ key }: OptionChoice): void => {
    setError(null);
    if (pending === undefined) add.mutate({ target: id, choice: { key } }, { onError: failed });
    else update.mutate({ id: pending.id, choice: { key } }, { onError: failed });
  };
  const cancel = (): void => {
    if (pending === undefined) return;
    setError(null);
    remove.mutate(pending.id, { onError: failed });
  };
  return (
    <>
      <OptionList options={item.options ?? []} previous={previous ?? null} decided={decided} previousDecided={previousDecided} choice={choice} onChoose={choose} onCancelChoice={cancel} choosableKeys={new Set((current ?? []).map((option) => option.key))} />
      {error === null ? null : (
        <p role="alert" className={classes.error}>
          {error}
        </p>
      )}
    </>
  );
};

/** 項目へ向けた利用者のレビュー中の書き込みの件数。配る書き出しでは 0 */
const useItemThreadCount = ({ id, embedded }: { id: string; embedded: boolean }): number => {
  // スレッドは外枠が読み込む。ここでは読み込みを開始せず、読み込んだ分を使用する
  const threads = useQuery({ ...threadsQuery(), enabled: false });
  const comments = useQuery({ ...commentsQuery(), enabled: !embedded });
  if (embedded) return 0;
  const threadList = threads.data?.status === 200 ? ((threads.data.data.threads as unknown as Thread[] | undefined) ?? []) : [];
  const pending = comments.data?.status === 200 ? ((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? []) : [];
  return pendingCommentCounts({ pending, threads: threadList })[id] ?? 0;
};

/** 後ろの一覧の、開いている項目の行・カード */
const OPENED_ROW_SELECTOR = '#main [aria-current="true"]';

/** 見出しと本文。パネルと全画面が共通で使用する */
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
export const DetailContent = ({ id, index, full, sibling: siblingProp, selection, onSelectTab }: Omit<DetailContentProps, "onClose" | "onTitle">) => {
  const { search, openItem: openTarget, closeItem, setFull, setHeading, setDiff, fromList, openSibling, locateItem } = usePreviewSearch();
  // 詳細の中のリンクから移る
  const openItem = (target: string): void => { openTarget({ id: target, within: true }); };
  const orders = useListOrderStore((state) => state.orders);
  const statuses = useListOrderStore((state) => state.statuses);
  const requestLocate = useListOrderStore((state) => state.requestLocate);
  const visibleKinds = useVisibleKinds();
  const threadLinks = useThreadLinks();
  const commentCount = useItemThreadCount({ id, embedded: isEmbedded() });
  const record = useRecordLookup({ index, onOpenItem: openItem });
  // 一覧から開いた項目で、後ろの画面の今の並びにあるときだけ、前後の項目へ移る
  const found = fromList ? siblingOf({ orders, id }) : null;
  // 前後の項目へ移り、後ろの一覧をその項目のあるページにする。後ろの一覧の、開いている項目の行・カードにフォーカスがあるときと、その一覧へフォーカスを移し終えていないときは、移った先の行・カードへフォーカスを移す
  const moveTo = (next: string | null): void => {
    if (next === null) return;
    const tab = search.tab ?? "overview";
    const fromRow = document.activeElement?.matches(OPENED_ROW_SELECTOR) === true;
    const moving = useListOrderStore.getState().locating?.tab === tab;
    openSibling({ id: next, within: true, turn: pageTurnOf({ orders, statuses, id: next }) });
    if (fromRow || moving) requestLocate({ id: next, tab });
  };
  const sibling: SiblingNavProps | null =
    siblingProp !== undefined
      ? siblingProp
      : found === null
        ? null
        : {
            position: found.position,
            total: found.total,
            onPrev: () => { moveTo(found.prev); },
            onNext: () => { moveTo(found.next); },
          };
  const { point } = useDiffView();
  // 押したタグを後ろの画面の絞り込みに加える（後ろの画面が概要なら項目の種類の画面へ移る）
  const { addTag } = useScreenFilters(search.tab ?? "overview");
  const selectTag = (name: string): void => {
    addTag({ tag: name, kindTab: kindOfId(id) ?? undefined });
  };
  const { edits } = useRecords();
  const add = useAddEdit();
  const cancel = useCancelEdit();
  const flight = useSingleFlight();
  const queryClient = useQueryClient();
  // 記録を取得し直し、配信元につながらなかった外部の資料の本文を取り直す
  const retryExternal = (): void => { void queryClient.refetchQueries({ queryKey: recordsQuery().queryKey }); };
  // 本文を取得できた外部の資料だけ、AI が修正できるかを確認する。取得し直している間は前の結果を出したままにする
  const checksCommit = !isEmbedded() && index.byId.get(id)?.item.external !== undefined && index.data.external_docs?.[id]?.status === "ok";
  const commitCheck = useQuery({ ...externalCommitCheckQuery(id), enabled: checksCommit });
  const uncommittable = checksCommit && !commitCheck.isError && commitCheck.data?.status === 200 ? commitCheck.data.data.uncommittable : null;
  const [editing, setEditing] = useState(false);
  // 選んでいるタブ。項目を移ったら本文に戻す
  const currentTab = selection?.id === id ? selection.tab : "main";
  // 本文の差分の見せ方。開いた項目ごとに「描いた結果」から始め、選んだ回数で押し直しを描き直す
  const [diffView, setDiffView] = useState<{ id: string; view: BodyDiffView; nonce: number }>({ id, view: "rendered", nonce: 0 });
  const view = diffView.id === id ? diffView.view : "rendered";
  const [diagram, setDiagram] = useState<Omit<DiagramViewerProps, "onClose"> | null>(null);
  const blockedEdits = useEditSessionStore((state) => state.blocked);
  // 単語の差分の打ち切りの時刻は、描き直す項目と時点ごとに 1 つ
  // eslint-disable-next-line react-hooks/exhaustive-deps -- 項目と時点が変わるたびに決定し直す
  const deadline = useMemo(() => nextDiffDeadline(), [id, point?.sel]);
  const prefs = usePrefs();
  // 本文の見せ方（端末の上書き）
  const display = prefs.sectionFold === false ? BODY_VIEW_FOLD_OFF : BODY_VIEW_DEFAULT;
  // 本文の先頭のタイトルが、本文のスクロール領域の上へ隠れているか
  const [titleElement, setTitleElement] = useState<HTMLElement | null>(null);
  // 本文のスクロール領域（下端のコメントの入力が、選んだ箇所の起点を出すかを確認する）
  const bodyScroller = useCallback(() => titleElement?.closest(".panel-body") ?? null, [titleElement]);
  const [titleOut, setTitleOut] = useState(false);
  useEffect(() => {
    const scroller = titleElement?.closest(".panel-body") ?? null;
    if (titleElement === null || scroller === null) return undefined;
    const update = (): void => {
      setTitleOut(titleElement.getBoundingClientRect().bottom <= scroller.getBoundingClientRect().top);
    };
    scroller.addEventListener("scroll", update, { passive: true });
    const stopWatchingFonts = watchFonts(update);
    return () => {
      scroller.removeEventListener("scroll", update);
      stopWatchingFonts();
    };
  }, [titleElement]);
  // コメントの一覧から開いたとき、描いた本文の中の書き込みの箇所を示す（描き終えるのを本文の要素の変化で待ち、本文を描き直したら示し直す）
  const loc = useLocationHighlight(id);
  useEffect(() => {
    const root = titleElement?.closest(".panel-body") ?? null;
    if (loc === null || root === null) return undefined;
    const ready = loc.kind === "value" ? `[${VALUE_KEY_ATTR}]` : `[data-body-view] .md [${LINE_ATTR}], [data-body-view] iframe[${HTML_BODY_ATTR}]`;
    let shown: Element | null = null;
    let clear = (): void => undefined;
    const observer = new MutationObserver(() => { apply(); });
    const apply = (): void => {
      const drawn = root.querySelector(ready);
      if (drawn === null || drawn === shown) return;
      shown = drawn;
      clear();
      clear = applyHighlight({ root, loc });
    };
    observer.observe(root, { childList: true, subtree: true });
    apply();
    return () => {
      observer.disconnect();
      clear();
    };
  }, [titleElement, loc]);
  const entry = index.byId.get(id);
  if (entry === undefined) return null;
  const { kind } = entry;
  const diff = resolveDiff({ id, index, diff: point });
  const item = diff?.shown ?? entry.item;
  const keys = diff?.keys ?? null;
  const related = relatedItems({ id, index });
  const source = diff?.body ?? bodyTextOf({ data: index.data, item });
  const body = (label: string) =>
    source === undefined ? null : (
      <BodyView label={label} item={entry.item} id={id} index={index} source={source} versions={diff?.versions ?? null} diffShown={point !== null} view={view} viewNonce={diffView.nonce} display={display} heading={search.h} onOpen={openItem} onHeading={setHeading} onChangeSet={setDiff} onView={(next) => { setDiffView((previous) => ({ id, view: next, nonce: previous.nonce + 1 })); }} onDiagram={({ svg, ...figure }) => { setDiagram({ ...figure, svg: svg.outerHTML }); }} />
    );
  const relation = ({ label, ids }: { label: string; ids: readonly string[] }) => <RelatedList label={label} ids={ids} index={index} lookup={record.lookup} onOpen={record.onOpen} />;
  const list = ({ label, name, values }: { label: string; name: string; values: readonly string[] | undefined }) =>
    keys?.has(name) === true ? <Section label={label}><KeyDiff was={valueText(keys.left[name])} now={valueText(keys.right[name])} /></Section> : (values ?? []).length > 0 ? <Section label={label}><div className={classes.tags}><TagList values={values} /></div></Section> : null;
  const previous = keys?.has("options") === true ? (keys.left["options"] as Item["options"]) ?? [] : null;
  // 「不採用」を出すかは、表示しているバージョンの状態で決める（差分の表示の間は今の検討事項の状態と違うことがある）
  const decided = ADOPTED_STATUSES.has(String(item.status));
  const previousDecided = keys !== null && ADOPTED_STATUSES.has(String(keys.left["status"]));
  const description = <Labelled label="説明" name="description" value={item.description} keys={keys} />;
  const byKind: Record<Kind, ReactNode> = {
    decisions: (
      <>
        <KeyLead name="lead" value={item.lead} keys={keys} />
        {(item.options ?? []).length > 0 || previous !== null ? (
          <Section label="案">
            {/* 選べるかは差分の表示に関わらず、今の検討事項の状態と今の案で決める */}
            {!isEmbedded() && CHOOSABLE_STATUSES.has(String(entry.item.status)) ? <ChoosableOptions id={id} item={item} previous={previous} current={entry.item.options} decided={decided} previousDecided={previousDecided} /> : <OptionList options={item.options ?? []} previous={previous} decided={decided} previousDecided={previousDecided} />}
          </Section>
        ) : null}
        {item.answer !== undefined || item.reason !== undefined || keys?.has("answer") === true || keys?.has("reason") === true ? (
          <Section label="採用した案と理由">
            <Labelled label="決定内容" name="answer" value={item.answer} keys={keys} />
            <Labelled label="理由" name="reason" value={item.reason} keys={keys} />
          </Section>
        ) : null}
        {body("本文")}
      </>
    ),
    tasks: (
      <>
        <Labelled label="理由" name="reason" value={item.reason} keys={keys} />
        {relation({ label: "進める検討事項", ids: refsOf({ item, type: "for" }) })}
        {relation({ label: "前提", ids: related.prerequisites })}
        {relation({ label: "結果", ids: item.result === undefined ? [] : [item.result] })}
        {body("本文")}
      </>
    ),
    research: (
      <>
        <KeyLead name="question" value={item.question} keys={keys} />
        {description}
        <Labelled label="結論" name="conclusion" value={item.conclusion} keys={keys} />
        {list({ label: "エイリアス", name: "aliases", values: item.aliases })}
        {body("本文")}
      </>
    ),
    docs: (
      <>
        {description}
        {list({ label: "エイリアス", name: "aliases", values: item.aliases })}
        {body("本文")}
      </>
    ),
    terms: (
      <>
        <Labelled label="意味" name="meaning" value={item.meaning} keys={keys} />
        {list({ label: "別名", name: "aliases", values: item.aliases })}
        {list({ label: "使わない表記", name: "avoid", values: item.avoid })}
        {body("本文")}
      </>
    ),
    notes: (
      <>
        <KeyLead name="content" value={item.content} keys={keys} />
        {body("本文")}
      </>
    ),
    logs: body("要約"),
  };
  // 検討事項の関係する項目は、リンク・関連・参照元と同じ補足の欄に並べる
  const supplementsByKind: Partial<Record<Kind, ReactNode>> = {
    decisions: (
      <>
        {relation({ label: "前提", ids: related.prerequisites })}
        {relation({ label: "後続の項目", ids: related.successors })}
        {relation({ label: "派生元", ids: related.parents })}
        {relation({ label: "派生した項目", ids: related.children })}
        {relation({ label: "関連タスク", ids: related.tasks })}
        {relation({ label: "経緯（会話ログ）", ids: related.logs })}
      </>
    ),
  };
  // 差分の表示の間と配る書き出しは編集・確認済みを出さない。外部の資料は画面から編集しない
  const embedded = isEmbedded();
  const canComment = point === null && !embedded;
  const canEdit = canComment && entry.item.external === undefined;
  const valueLinks: ValueLinks = { index, selfId: id, onOpen: openItem, threads: embedded ? null : threadLinks.threads, onOpenThread: threadLinks.onOpenThread, comments: canComment };
  const marks: Record<string, PendingMarkKind> = {};
  const blockedIds = new Set(blockedEdits.map((entry) => entry.id));
  const blockedByKey: Record<string, BlockedEdit> = {};
  for (const edit of edits.filter((candidate) => candidate.target === id)) {
    const name = edit.op === "adopt" ? String(edit.value) : edit.key;
    if (name === null) continue;
    marks[name] = pendingMarkOf({ edits, blocked: blockedIds, target: id, key: name }) ?? "pending";
    const entry = blockedEdits.find((candidate) => candidate.id === edit.id);
    if (entry !== undefined) blockedByKey[name] = entry;
  }
  const removal = edits.find((edit) => edit.target === id && edit.op === "item-remove");
  const referrers = index.referencedBy.get(id) ?? [];
  const change = ({ op, key, value }: EditChange): void => { add.mutate({ op, target: id, key, value }); };
  const selectTab = (next: DetailTab): void => { onSelectTab({ id, tab: next }); };
  // 一覧で場所を表示する。開いている項目を並べる画面（外部の資料は「外部」タブ）へ移る。詳細の全画面・編集の表示では出さない。表示しない種類と、同じ画面の絞り込みで一覧から除外されている項目では押せない
  const locateTab = tabOfItem({ item: entry.item, kind });
  const locate: HeaderLocate | null =
    full || editing
      ? null
      : {
          disabled: !visibleKinds.has(kind) ? "hidden" : locateTab === search.tab && !orders.some((order) => order.includes(id)) ? "filtered" : null,
          onLocate: () => {
            locateItem(locateTab);
            requestLocate({ id, tab: locateTab });
          },
        };
  return (
    <ValueLinksContext.Provider value={valueLinks}>
    <DiffDeadlineContext.Provider value={deadline}>
      <DetailHeader item={entry.item} kind={kind} index={index} full={full} editable={canEdit} editing={editing} pending={pendingMarkOf({ edits, blocked: blockedIds, target: id })} showTitle={titleElement !== null && titleOut} lookup={record.lookup} onOpenRecord={record.onOpen} onToggleEdit={() => { setEditing(!editing); }} onToggleFull={() => { setFull(!full); }} onClose={closeItem} sibling={sibling} tabSwitch={editing ? null : { tab: currentTab, onTab: selectTab, comments: !embedded, commentCount }} locate={locate} />
      {/* タブを切り替えるたびに本文のスクロール領域を描き直し、そのタブの位置へ戻す。見出しを示して開いた本文は見出しへの移動を優先する */}
      <DiffMinimap key={currentTab} scrollId={`detail:${id}:${currentTab}`} shown={diff !== null && prefs.minimap !== false && view !== "source"} initialScrollTop={search.h !== undefined && currentTab === "main" ? undefined : readBodyScroll({ id, tab: currentTab })} onBodyScroll={(top) => { writeBodyScroll({ id, tab: currentTab, top }); }}>
        {editing ? (
          <DetailEditor index={index} kind={kind} item={entry.item} marks={marks} blocked={blockedByKey} removing={removal !== undefined} removePending={flight.running} removedOptions={edits.filter((edit) => edit.target === id && edit.op === "option-remove").map((edit) => edit.key ?? "")} referrers={referrers} usedTags={[...new Set([...index.byId.values()].flatMap(({ item: other }) => tagNames(other.tags)))]} body={bodyTextOf({ data: index.data, item: entry.item })} onChange={change} onRemove={() => { flight.run({ task: () => add.mutateAsync({ op: "item-remove", target: id }) }); }} onCancelRemove={() => { if (removal !== undefined) flight.run({ task: () => cancel.mutateAsync(removal.id) }); }} />
        ) : (
          <div className={classes.diffHead}>
            {diff === null ? null : (
              <div className={classes.diffPoint}>
                <span className={classes.diffLabel}>
                  <Icon name="history" className={classes.icon} />
                  {diff.point.name}
                </span>
                <span className={classes.term}>{diff.point.sub}</span>
              </div>
            )}
            {diff?.versions?.trimmed === true ? <p role="note" className={classes.note}>{NOTE_TRIMMED}</p> : null}
            <DetailSupplements
              tab={currentTab}
              main={
                <>
            <div data-key="status">{keys?.has("status") === true ? <KeyDiff was={<Status value={keys.left["status"]} />} now={<Status value={keys.right["status"]} />} plain /> : <Status value={item.status} />}</div>
            <h2 ref={setTitleElement} tabIndex={-1} data-key="title" className={classes.title}>
              {keys?.has("title") === true ? <KeyValue name="title" value={item.title} keys={keys} /> : (
                <span>
                  {/* タイトルが空の項目は、空の見出しにせず項目の ID を出す */}
                  {item.title.trim() === "" ? item.id : <RecordText text={item.title} mode="link" lookup={record.lookup} onOpen={record.onOpen} />}
                </span>
              )}
              {diff?.kind === "new" ? <DiffMark kind="new" labeled /> : null}
              {item.withdrawn === true ? <WithdrawnBadge large /> : null}
            </h2>
            <Meta item={item} keys={keys} onSelectTag={point === null && !full ? selectTag : undefined} />
            {entry.item.external === undefined ? null : <ExternalDocInfo external={entry.item.external} state={index.data.external_docs?.[id]} uncommittable={uncommittable} onRetry={retryExternal} />}
            {KIND_SPECS[kind].withdrawable ? <Labelled label="取り下げた理由" name="reason" value={item.reason} keys={keys} /> : null}
            {byKind[kind]}
                </>
              }
              supplements={
                <>
            {supplementsByKind[kind]}
            {(item.links ?? []).length > 0 ? (
              <Section label="リンク">
                <ul className={classes.section}>
                  {(item.links ?? []).map((link) => (
                    <li key={link.url} className={classes.item}>
                      <Icon name="link" className={classes.linkIcon} />
                      <a href={link.url} target="_blank" rel="noopener noreferrer" className={classes.link}>
                        <RecordText text={link.title} mode="marker" lookup={record.lookup} />
                      </a>
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}
            {relation({ label: KIND_SPECS[kind].view.provenance ? "更新した項目" : "関連する項目", ids: related.related })}
            {relation({ label: "参照元", ids: related.referencedBy })}
                </>
              }
              comments={
                embedded ? null : (
                  <DetailReviewComments id={id} view={full ? "full" : "panel"} index={index} titles={(target) => index.byId.get(target)?.item.title ?? null} changeSets={(set) => index.data.changes.sets.find((one) => one.id === set)?.summary ?? null} onOpenItem={openItem} onOpenChangeSet={setDiff} />
                )
              }
            />
          </div>
        )}
      </DiffMinimap>
      {embedded || editing ? null : <DetailComments id={id} view={full ? "full" : "panel"} scroller={bodyScroller} />}
      {diagram === null ? null : <DiagramViewer {...diagram} onClose={() => { setDiagram(null); }} />}
    </DiffDeadlineContext.Provider>
    </ValueLinksContext.Provider>
  );
};

const KeyLead = ({ name, value, keys }: { name: string; value: string | undefined; keys: KeyDiffs | null }) => {
  if ((value === undefined || value === "") && keys?.has(name) !== true) return null;
  return (
    <div data-key={name}>
      <KeyValue name={name} value={value} keys={keys} top />
    </div>
  );
};

type DetailPanelProps = {
  id: string;
  index: RecordIndex;
  sibling?: SiblingNavProps | null;
  /** コメントの一覧から開いたか。真のときは data-raised を付け、幅 900px 以下ではコメントの一覧とトップバーより前に出す */
  raised?: boolean;
  /** グレーアウトの下にならず、左のパネルと重なり順を競うか */
  overlapsLeft?: boolean;
  /** 後ろの画面として操作できなくするか */
  inert?: boolean;
  /** 選んでいる項目とタブの組 */
  selection: { id: string; tab: DetailTab } | null;
  onSelectTab: (selection: { id: string; tab: DetailTab }) => void;
};

export const DetailPanel = ({ id, index, sibling, raised = false, overlapsLeft = false, inert = false, selection, onSelectTab }: DetailPanelProps) => {
  const storedDetail = usePanelWidthStore((state) => state.detailWidth);
  const setDetailWidth = usePanelWidthStore((state) => state.setDetailWidth);
  const commitDetailWidth = usePanelWidthStore((state) => state.commitDetailWidth);
  const front = usePanelFrontStore((state) => state.front === "detail");
  const bringToFront = usePanelFrontStore((state) => state.bringToFront);
  const { closeItem } = usePreviewSearch();
  useEscapeLayer({ layer: "right", onEscape: closeItem });
  const viewport = useViewportWidth();
  const max = detailPanelMax(viewport);
  const width = clampWidth({ width: currentDetailWidth({ detailWidth: storedDetail }), min: DETAIL_PANEL_WIDTH.min, max });

  // 詳細パネルは URL の search で開き・項目を移り、開く経路が 1 つではないため、開いたときと項目が変わったときに前に出す
  useEffect(() => {
    bringToFront("detail");
  }, [id, bringToFront]);

  return (
    <aside
      aria-label="詳細"
      inert={inert}
      data-raised={raised ? "" : undefined}
      style={{ width }}
      data-layer={overlapsLeft ? (front ? "front" : "back") : undefined}
      className={classes.panel}
      onPointerDownCapture={() => { bringToFront("detail"); }}
      onFocusCapture={() => { bringToFront("detail"); }}
    >
      <PanelResizer
        side="left"
        width={width}
        min={DETAIL_PANEL_WIDTH.min}
        max={max}
        step={DETAIL_PANEL_WIDTH.step}
        label="詳細パネルの幅"
        onChange={(next) => {
          bringToFront("detail");
          setDetailWidth(next);
        }}
        onCommit={commitDetailWidth}
      />
      <DetailContent key={id} id={id} index={index} full={false} sibling={sibling} selection={selection} onSelectTab={onSelectTab} />
    </aside>
  );
};
