// コメントの一覧（画面設計『コメントの一覧.tsx』）。スレッドを状態・タグ・項目で絞って並べ、新規スレッドを作成する左のパネル。パネルの中をスレッド・レビュー中の書き込みの画面と切り替える
import { ActionIcon, Button } from "@mantine/core";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { ReviewView } from "@/features/comments/review/review-view";
import { ThreadRow } from "@/features/comments/shared/thread-row";
import { useCommentData } from "@/features/comments/shared/use-comment-data";
import { ThreadView } from "@/features/comments/thread/thread-view";
import { LeftPanel } from "@/shared/components/left-panel";
import { ListPager } from "@/shared/components/list-pager";
import { Icon } from "@/shared/components/icon";
import { SegmentedButtons } from "@/shared/components/segmented-buttons";
import { focusAfterAdded, SendForm, type SendStatus } from "@/shared/components/send-form";
import { AppError } from "@/shared/core/app-error";
import { pendingThreads, threadCounts, visibleThreads, type ThreadFilter } from "@/shared/core/comments";
import { pageOf } from "@/shared/core/paging";
import { useAddComment, useSaveDraft } from "@/shared/hooks/use-comments";
import { useVoiceInput } from "@/shared/hooks/use-voice-input";
import { useEscapeLayer } from "@/shared/hooks/use-escape-close";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRecordLookup } from "@/shared/hooks/use-record-lookup";
import { useRecords } from "@/shared/hooks/use-records";
import { useFocusAfterAddTarget, usePrefs, writePrefs } from "@/shared/stores/prefs-store";
import { readVoiceState } from "@/shared/stores/voice-store";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";

import classes from "./comments-panel.module.css";

const FILTERS = [
  { key: "open", label: "オープン" },
  { key: "closed", label: "クローズ" },
  { key: "all", label: "すべて" },
] as const satisfies readonly { key: ThreadFilter; label: string }[];

type CommentsPanelProps = {
  onOpenItem: (id: string) => void;
  onOpenChangeSet: (id: string) => void;
  /** この一覧から開いた詳細パネルをグレーアウトの上に出しているか。真の間はモーダルにしない */
  detailRaised?: boolean;
  /** 前に出した右のパネルの後ろとして、操作できなくするか */
  inert?: boolean;
};

/** 新規スレッドの入力の、音声入力の識別 */
const NEW_THREAD_VOICE_KEY = "new-thread";

type FreeState = { body: string; status: SendStatus; count: number | null; detail: string | null };

/** 新規スレッドの入力の見出し */
const NEW_THREAD_LABEL = "新規スレッド";

/** 新規スレッドの入力。閉じて画面から削除されても録音と文字起こしは続ける */
const NewThreadForm = ({ free, setFree }: { free: FreeState; setFree: (next: FreeState | ((current: FreeState) => FreeState)) => void }) => {
  const add = useAddComment();
  const flight = useSingleFlight();
  const saveDraft = useSaveDraft();
  const focusTarget = useFocusAfterAddTarget();
  // 溜めた後にフォーカスを移す、新規スレッドの入力の form
  const sendForm = useRef<HTMLFormElement>(null);
  // 溜めた後に入力を空にし、入力欄が画面にある間に溜めたときだけフォーカスを移す
  const showAdded = ({ count, away }: { count: number | null; away: boolean }): void => {
    const saved: FreeState = { body: "", status: "saved", count, detail: null };
    if (away) {
      setFree(saved);
      return;
    }
    flushSync(() => { setFree(saved); });
    focusAfterAdded({ form: sendForm.current, target: focusTarget });
  };
  const voice = useVoiceInput({
    key: NEW_THREAD_VOICE_KEY,
    destination: { target: null, loc: null },
    view: "comments",
    label: NEW_THREAD_LABEL,
    body: free.body,
    onBodyChange: (next) => {
      setFree({ body: next, status: "idle", count: null, detail: null });
      saveDraft({ draft: { target: null, loc: null, thread: null, body: next }, now: true });
    },
    getSelection: () => {
      const field = document.querySelector<HTMLTextAreaElement>(`form[data-collapsed] textarea, form:not([data-id]) textarea[aria-label="${NEW_THREAD_LABEL}"]`);
      return { start: field?.selectionStart ?? free.body.length, end: field?.selectionEnd ?? free.body.length };
    },
    onAdded: (added) => {
      saveDraft({ draft: { target: null, loc: null, thread: null, body: "" }, now: true });
      showAdded(added);
    },
  });
  return (
            <SendForm
              formRef={sendForm}
              target={null}
              loc={null}
              label={NEW_THREAD_LABEL}
              body={free.body}
              status={voice.status === "idle" ? free.status : voice.status}
              count={free.count}
              detail={voice.status === "idle" ? free.detail : voice.detail}
              voice={voice.voice}
              voiceReason={voice.voiceReason}
              elapsed={voice.elapsed}
              levels={voice.levels}
              finishing={voice.finishing}
              onVoiceStart={() => void voice.onVoiceStart()}
              onVoiceCancel={voice.onVoiceCancel}
              onVoicePause={voice.onVoicePause}
              onVoiceResume={voice.onVoiceResume}
              onVoiceDone={(finish) => void voice.onVoiceDone(finish)}
              onVoiceBlocked={voice.onVoiceBlocked}
              onInput={(next) => {
                voice.clearResult();
                setFree({ body: next, status: "idle", count: null, detail: null });
                saveDraft({ draft: { target: null, loc: null, thread: null, body: next } });
              }}
              onSubmit={({ body: text }) => {
                setFree((current) => ({ ...current, status: "saving" }));
                flight.run({ task: () => add.mutateAsync(
                  { body: text },
                  {
                    onSuccess: (result) => { showAdded({ count: (result as { count?: number }).count ?? null, away: false }); },
                    onError: (error) => { setFree((current) => ({ ...current, status: "failed", detail: error instanceof AppError ? error.message : null })); },
                  },
                ) });
              }}
            />
  );
};

const STATE_TEXT: Record<ThreadFilter, string> = { open: "オープンの", closed: "クローズの", all: "" };

/** 0 件のときの文言（タグで絞っていれば頭に「タグ「{タグ}」の」を付ける） */
const emptyText = ({ filter, tag }: { filter: ThreadFilter; tag: string | null }): string =>
  `${tag === null ? "" : `タグ「${tag}」の`}${STATE_TEXT[filter]}スレッドはありません。`;

export const CommentsPanel = ({ onOpenItem, onOpenChangeSet, detailRaised = false, inert = false }: CommentsPanelProps) => {
  const { search, setPanel, setComments } = usePreviewSearch();
  const data = useCommentData();
  const pinned = usePrefs().commentsPinned === true;
  const filter: ThreadFilter = search.tstatus ?? "open";
  const tag = search.ttag ?? null;
  const { index } = useRecords();
  const record = useRecordLookup({ index, onOpenItem });
  // 新規スレッドの下書き（項目を指さない、箇所を持たない下書き）
  const draft = data.drafts.find((entry) => entry.target === null && entry.loc === null && entry.thread === null)?.body ?? "";
  // 新規スレッドの入力で音声入力中なら、入力を出して開く
  const [composing, setComposing] = useState(() => readVoiceState().session?.key === NEW_THREAD_VOICE_KEY);
  const heading = useRef<HTMLHeadingElement>(null);
  const composer = useRef<HTMLDivElement>(null);
  // 開いたときに見出しへフォーカスを移す（パネルが Esc を受ける）
  useEffect(() => {
    heading.current?.focus();
  }, []);
  // 新規スレッドの入力を出したら、入力欄へフォーカスを移す
  useEffect(() => {
    if (composing) composer.current?.querySelector("textarea")?.focus();
  }, [composing]);
  const [free, setFree] = useState<FreeState>(() => ({ body: draft, status: "idle", count: null, detail: null }));
  const close = (): void => {
    setPanel(undefined);
  };
  const counts = threadCounts({ threads: data.threads, tag });
  const rows = visibleThreads({ threads: data.threads, filter, tag });
  const pending = pendingThreads({ items: data.items, filter, tag });
  const shownPage = search.tpage ?? 1;
  const { page, items: pageRows } = pageOf({ items: rows, page: shownPage });
  const list = useRef<HTMLUListElement>(null);
  const setPage = (next: number): void => { setComments({ tpage: next === 1 ? undefined : next }); };
  // スレッドを読み込んだ後に、最後のページを超えた URL のページを収める
  useEffect(() => {
    if (data.threadsLoaded && page !== shownPage) setPage(page);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- setPage は描画ごとに作り直される
  }, [data.threadsLoaded, page, shownPage]);
  // 一覧に並ぶスレッドの ID の順（開いているスレッドが一覧から消えた後も、消える前の順を保つ）
  const order = [...pending.map((item) => item.id), ...rows.map((thread) => thread.id)];
  const lastOrder = useRef(order);
  useEffect(() => {
    if (search.thread === undefined || order.includes(search.thread)) lastOrder.current = order;
  });
  // 一覧へ戻った後、次に描いた一覧でフォーカスを戻すスレッドの ID と、行が無いときに移す先の候補の順（「一覧へ戻る」では空）
  const focusRow = useRef<{ from: string; fallback: string[] } | null>(null);
  const emptyRef = useRef<HTMLParagraphElement>(null);
  // スレッドの一覧へ戻り、描き直した一覧の開いていた行へフォーカスを戻す
  const backToList = (): void => {
    focusRow.current = search.thread === undefined ? null : { from: search.thread, fallback: [] };
    setComments({ thread: undefined });
  };
  // スレッドとレビュー中の書き込みの画面の Esc は、パネルを閉じずに前の画面へ戻る
  const onList = search.review === undefined && search.thread === undefined;
  useEscapeLayer({ layer: "left", onEscape: () => {
    if (search.review !== undefined) setComments({ review: undefined });
    else if (search.thread !== undefined) backToList();
    else close();
  } });
  // クローズにして一覧へ戻り、開いていた行、無ければ次の行、無ければ前の行、行が 1 件も無ければ空の表示へフォーカスを移す
  const backAfterClosed = (): void => {
    const from = search.thread;
    if (from === undefined) return;
    const ids = lastOrder.current;
    const at = ids.indexOf(from);
    focusRow.current = { from, fallback: at < 0 ? [] : [...ids.slice(at + 1), ...ids.slice(0, at).reverse()] };
    setComments({ thread: undefined });
  };
  // 一覧を描いた後に 1 回だけ、開いていた行へフォーカスを移す（「一覧へ戻る」で行が無ければ移さない）
  useEffect(() => {
    const entry = focusRow.current;
    if (entry === null || search.thread !== undefined || search.review !== undefined) return;
    focusRow.current = null;
    const rowOf = (id: string): HTMLElement | null => document.querySelector<HTMLElement>(`[data-focus="thread:${id}"], [data-focus="thread:new:${id}"]`);
    const found = [entry.from, ...entry.fallback].map(rowOf).find((element) => element !== null);
    if (found !== undefined) {
      found.focus();
      return;
    }
    if (entry.fallback.length > 0 || order.length === 0) emptyRef.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 一覧へ戻ったときだけ移す
  }, [search.thread, search.review]);
  const repliesOf = new Set(data.items.map((item) => item.thread).filter((thread): thread is string => thread !== null));
  const header = (
    <div className={classes.header}>
      <h2 ref={heading} tabIndex={-1} className={classes.title}>
        コメント
      </h2>
      {search.review === undefined ? (
        <Button variant="default" aria-label={`レビュー中の書き込みを確かめる（${String(data.items.length)} 件）`} onClick={() => { setComments({ review: "1" }); }}>
          レビュー中
          <span data-filled={data.items.length > 0 || undefined} className={classes.reviewCount}>{data.items.length}</span>
        </Button>
      ) : null}
      <ActionIcon variant="subtle" aria-pressed={pinned} aria-label={pinned ? "ピン止めを外す（外側を押したら閉じる）" : "ピン止めする（外側を押しても閉じない）"} data-tooltip={pinned ? "ピン止めを外す" : "ピン止めする"} onClick={() => { writePrefs({ commentsPinned: pinned ? null : true }); }}>
        <Icon name={pinned ? "lock" : "unlock"} className={pinned ? classes.pinned : undefined} />
      </ActionIcon>
      <ActionIcon variant="subtle" aria-label="コメントの一覧を閉じる" data-tooltip={onList ? "閉じる（Esc）" : "閉じる"} aria-keyshortcuts={onList ? "Escape" : undefined} onClick={close}>
        <Icon name="x" />
      </ActionIcon>
    </div>
  );
  const body = (() => {
    if (search.review !== undefined) {
      return <ReviewView data={data} highlight={search.thread ?? null} onBack={() => { setComments({ review: undefined }); }} onOpenThread={(id) => { setComments({ review: undefined, thread: id }); }} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet} />;
    }
    if (search.thread !== undefined) {
      return <ThreadView key={search.thread} id={search.thread} data={data} onBack={backToList} onClosed={backAfterClosed} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet} />;
    }
    return (
      <div className={classes.listView}>
        <div className={classes.filters}>
          <SegmentedButtons
            label="スレッドの状態で絞る"
            items={FILTERS.map((entry) => ({ value: entry.key, label: entry.label, count: counts[entry.key] }))}
            value={filter}
            onChange={(next) => { setComments({ tstatus: next === "open" ? undefined : next }); }}
            className={classes.filterGroup}
          />
        </div>
        {tag === null ? null : (
          <div className={classes.tagFilter}>
            <span>#{tag}</span>
            <ActionIcon variant="subtle" aria-label={`タグ「${tag}」の絞り込みを外す`} data-tooltip={`タグ「${tag}」の絞り込みを外す`} onClick={() => { setComments({ ttag: undefined }); }}>
              <Icon name="x" />
            </ActionIcon>
            <span className={classes.tagCount}>{`${String(rows.length)} / ${String(visibleThreads({ threads: data.threads, filter, tag: null }).length)} 件`}</span>
          </div>
        )}
        {data.threadsError === null ? null : (
          <p role="alert" className={classes.error}>
            <Icon name="alert" />
            <span>{`スレッドを読めませんでした。${data.threadsError.detail ?? "サーバーが止まっています。再起動してから開いてください。"}`}</span>
          </p>
        )}
        <ul ref={list} className={classes.threads}>
          {pending.map((item) => (
            <ThreadRow key={item.id} pending={item} lookup={record.lookup} nameOf={data.nameOf} folderOf={data.folderOf} onOpen={(id) => { setComments({ thread: id }); }} onTag={() => undefined} />
          ))}
          {pageRows.map((thread) => (
            <ThreadRow key={thread.id} thread={thread} hasPendingReply={repliesOf.has(thread.id)} activeTag={tag} lookup={record.lookup} nameOf={data.nameOf} folderOf={data.folderOf} onOpen={(id) => { setComments({ thread: id }); }} onTag={(next) => { setComments({ ttag: next === tag ? undefined : next }); }} />
          ))}
        </ul>
        {pending.length === 0 && rows.length === 0 && data.threadsError === null ? (
          <p ref={emptyRef} tabIndex={-1} className={classes.empty}>
            <Icon name="comment" />
            {emptyText({ filter, tag })}
          </p>
        ) : null}
        <div className={classes.pager}>
          <ListPager
            narrow
            label="スレッドの一覧"
            total={rows.length}
            page={page}
            onChange={(next) => {
              setPage(next);
              // 切り替えたページを描いた後に先頭から表示する
              requestAnimationFrame(() => { list.current?.scrollTo({ top: 0 }); });
            }}
          />
        </div>
        {composing ? (
          <div ref={composer} className={classes.composer}>
            <div className={classes.composerHead}>
              <h3 className={classes.heading}>{NEW_THREAD_LABEL}</h3>
              <ActionIcon variant="subtle" aria-label="新規スレッドの入力を閉じる" data-tooltip="閉じる" onClick={() => { setComposing(false); }}>
                <Icon name="x" />
              </ActionIcon>
            </div>
            <NewThreadForm free={free} setFree={setFree} />
          </div>
        ) : (
          <div className={classes.newThread}>
            <Button variant="default" onClick={() => { setComposing(true); }}>
              <Icon name="plus" />
              新規スレッド
            </Button>
          </div>
        )}
      </div>
    );
  })();
  return (
    <>
      {pinned ? null : <div data-scrim aria-hidden="true" className={classes.scrim} onClick={close} />}
      <LeftPanel
        opener="comments"
        as="section"
        role="dialog"
        aria-modal={!pinned && !detailRaised}
        aria-label="コメント"
        inert={inert}
        resizerLabel="コメントの一覧の幅"
        className={classes.panel}
      >
        {header}
        {body}
      </LeftPanel>
    </>
  );
};
