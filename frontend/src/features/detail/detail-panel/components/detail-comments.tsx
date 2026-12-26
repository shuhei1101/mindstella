// 詳細のコメント。詳細パネル・詳細の全画面の下端のコメントの入力と本文の選択から出す選んだ箇所のコメントの起点（DetailComments）と、本文の中のレビュー中のコメントの一覧（並びの切り替え・修正・削除・元に戻す・続きを表示。DetailReviewComments）を描く
import { ActionIcon, Button } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { Icon } from "@/shared/components/icon";
import { ReviewEditForm } from "@/features/comments/shared/review-edit-form";
import { ReviewBodyFold } from "@/shared/components/review-body-fold";
import { SelectionComment } from "@/shared/components/selection-comment";
import { focusAfterAdded, SendForm, type SendStatus } from "@/shared/components/send-form";
import { AppError } from "@/shared/core/app-error";
import { SEARCH_SELECTION_ACTION, type MdmarkCommentQuote, type MdmarkSelectionActionDetail } from "@/shared/adapters/mdmark-elements";
import { selectionLocation, VALUE_KEY_ATTR } from "@/shared/core/body-links";
import { FRAME_SELECTION_EVENT, type HtmlFrameSelection } from "@/shared/core/html-frame";
import { isChoice, commentNumber, reviewLabelOf, type Draft, type ReviewItem } from "@/shared/core/comments";
import { locationLabel, type Location, type RecordIndex } from "@/shared/core/records";
import { commentsQuery } from "@/shared/hooks/preview-queries";
import { useAddComment, useRemoveComment, useSaveDraft, useUpdateComment } from "@/shared/hooks/use-comments";
import { useTargetNames } from "@/shared/hooks/use-claude-md";
import { useLatest } from "@/shared/hooks/use-latest";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useReviewEditing } from "@/shared/hooks/use-review-editing";
import { useVoiceInput } from "@/shared/hooks/use-voice-input";
import type { VoiceView } from "@/shared/stores/voice-store";
import { useFocusAfterAddTarget, usePrefs, writePrefs } from "@/shared/stores/prefs-store";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";
import { PendingButton } from "@/shared/components/pending-button";

import classes from "./detail-comments.module.css";

/** 開く画面（詳細パネル・ワークスペースルールのペインか、その全画面） */
type DetailVoiceView = Extract<VoiceView, "panel" | "full">;

type DetailCommentsProps = {
  /** 開いている項目の ID */
  id: string;
  /** 録音を始めたときに記録する、開く画面 */
  view: DetailVoiceView;
  /** 選択を確認する本文のスクロール領域の要素 */
  scroller: () => Element | null;
};

type DetailReviewCommentsProps = {
  /** 開いている項目の ID */
  id: string;
  /** 録音を始めたときに記録する、開く画面 */
  view: DetailVoiceView;
  /** 本文の中の項目の ID・まとまりの説明 */
  titles: (id: string) => string | null;
  changeSets: (id: string) => string | null;
  /** 記録の索引（本文の項目の ID のツールチップ） */
  index: RecordIndex;
  onOpenItem: (id: string) => void;
  onOpenChangeSet: (id: string) => void;
};

/** レビュー中のコメントの一覧の要素に付けるマーカー（その中の選択では選んだ箇所の起点を出さない） */
const REVIEW_LIST_SELECTOR = "[data-review-comments]";

/** 選んだ箇所の起点を出す位置 */
type Entry = { anchor: { first: DOMRect; last: DOMRect }; area: { viewport: { width: number; height: number }; scroller: DOMRect }; loc: Location };

/** 範囲の最初と最後の矩形（矩形を測れない環境では空の矩形） */
const rectsOf = (range: Range): { first: DOMRect; last: DOMRect } => {
  const rects = typeof range.getClientRects === "function" ? [...range.getClientRects()] : [];
  const empty = new DOMRect();
  return { first: rects[0] ?? empty, last: rects.at(-1) ?? empty };
};

/** 選んだ箇所の起点を収める範囲（画面の大きさと、本文のスクロール領域の矩形） */
const entryArea = (scroller: Element): Entry["area"] => ({ viewport: { width: window.innerWidth, height: window.innerHeight }, scroller: scroller.getBoundingClientRect() });

const NO_ITEMS: readonly ReviewItem[] = [];

export const DetailComments = ({ id, view, scroller }: DetailCommentsProps) => {
  const comments = useQuery(commentsQuery());
  const body = comments.data?.status === 200 ? (comments.data.data as { items?: ReviewItem[]; drafts?: Draft[] }) : undefined;
  const host = useRef<HTMLDivElement>(null);
  const prefs = usePrefs();
  const formOpen = prefs.commentFormClosed !== true;
  const add = useAddComment();
  const flight = useSingleFlight();
  const focusTarget = useFocusAfterAddTarget();
  // 溜めた後にフォーカスを移す、下端のコメントの入力の form
  const sendForm = useRef<HTMLFormElement>(null);
  const saveDraft = useSaveDraft();
  const [loc, setLoc] = useState<Location | null>(null);
  const draft = (body?.drafts ?? []).find((one) => one.target === id && one.thread === null && JSON.stringify(one.loc) === JSON.stringify(loc))?.body ?? "";
  const [form, setForm] = useState<{ body: string | null; status: SendStatus; count: number | null; detail: string | null }>({ body: null, status: "idle", count: null, detail: null });
  const [entry, setEntry] = useState<Entry | null>(null);
  const { setSearch } = usePreviewSearch();

  // 本文の選択（ブラウザの選択の API）と同期して、選んだ箇所の起点を出す
  useEffect(() => {
    const element = host.current;
    if (element === null) return undefined;
    const sync = (): void => {
      const area = scroller();
      const selection = window.getSelection();
      if (area === null || selection === null || selection.rangeCount === 0 || selection.isCollapsed) {
        setEntry(null);
        return;
      }
      const range = selection.getRangeAt(0);
      // 本文の外と、コメントの入力・レビュー中のコメントの一覧の中の選択では出さない
      const common = range.commonAncestorContainer;
      const holder = common instanceof Element ? common : common.parentElement;
      const reviewList = holder?.closest(REVIEW_LIST_SELECTOR) ?? null;
      // `<mdmark-comments>` の中の選択は mdmark のコメントのボタンで受ける
      const quoted = holder?.closest("mdmark-comments") ?? null;
      if (!area.contains(common) || element.contains(common) || reviewList !== null || quoted !== null) {
        setEntry(null);
        return;
      }
      const location = selectionLocation(range);
      if (location === null) {
        setEntry(null);
        return;
      }
      setEntry({ anchor: rectsOf(range), area: entryArea(area), loc: location });
    };
    // 起点を押した操作（click）を先に通すため、離した後の確認は次の順番に回す
    const later = (): void => {
      window.setTimeout(sync, 0);
    };
    // HTML の本文の枠の中の選択は、親の画面の選択に現れないため、枠からの通知で受ける
    const onFrameSelection = (event: Event): void => {
      const area = scroller();
      if (area === null || !(event.target instanceof Element) || !area.contains(event.target)) return;
      const { detail } = event as CustomEvent<HtmlFrameSelection | null>;
      setEntry(detail === null ? null : { anchor: detail.rects, area: entryArea(area), loc: detail.loc });
    };
    document.addEventListener("pointerup", later);
    document.addEventListener("keyup", later);
    document.addEventListener(FRAME_SELECTION_EVENT, onFrameSelection);
    return () => {
      document.removeEventListener(FRAME_SELECTION_EVENT, onFrameSelection);
      document.removeEventListener("pointerup", later);
      document.removeEventListener("keyup", later);
    };
  }, [scroller]);

  const { nameOf } = useTargetNames();
  // 書き換えを描き終えてから、箇所を添えた入力欄へフォーカスを移す
  const focusAfter = ({ update, selector }: { update: () => void; selector: string }): void => {
    flushSync(update);
    host.current?.querySelector<HTMLElement>(selector)?.focus();
  };
  // 箇所を入力に添え、閉じていれば開いて入力欄へ移る
  const attachLoc = (location: Location): void => {
    focusAfter({ update: () => {
      if (!formOpen) writePrefs({ commentFormClosed: null });
      setLoc(location);
      setEntry(null);
    }, selector: "textarea[name=body]" });
  };
  const attach = useLatest(attachLoc);
  // 選んだ文字列の改行と連続する空白を空白 1 つにし、全体の検索のモーダルの検索の言葉にして開く
  const searchQuote = (quote: string): void => {
    setEntry(null);
    setSearch({ search: "1", q: quote.replace(/\s+/g, " ").trim() });
  };
  const search = useLatest(searchQuote);

  // 本文のスクロール領域の `<mdmark-comments>` で選んだ箇所を受け、送信元に最も近い値の欄のキーで箇所を作る
  useEffect(() => {
    const onQuote = (event: Event): void => {
      const area = scroller();
      const source = event.target;
      if (area === null || !(source instanceof Element) || !area.contains(source)) return;
      const { quote, prefix, suffix } = (event as CustomEvent<MdmarkCommentQuote>).detail;
      const key = source.closest(`[${VALUE_KEY_ATTR}]`)?.getAttribute(VALUE_KEY_ATTR) ?? null;
      attach.current(key === null ? { kind: "body", quote, prefix, suffix } : { kind: "value", key, quote, prefix, suffix });
    };
    // 選んだ箇所のボタンのうち検索のボタンだけを受け、コメントの入力に箇所を添えない
    const onAction = (event: Event): void => {
      const area = scroller();
      const source = event.target;
      if (area === null || !(source instanceof Element) || !area.contains(source)) return;
      const { id: action, quote } = (event as CustomEvent<MdmarkSelectionActionDetail>).detail;
      if (action === SEARCH_SELECTION_ACTION.id) search.current(quote);
    };
    // 要素のイベントがバブリングしなくても受けられるよう、捕捉の段階で受ける
    document.addEventListener("mdmark-comment-quote", onQuote, true);
    document.addEventListener("mdmark-selection-action", onAction, true);
    return () => {
      document.removeEventListener("mdmark-comment-quote", onQuote, true);
      document.removeEventListener("mdmark-selection-action", onAction, true);
    };
  }, [attach, scroller, search]);
  const text = form.body ?? draft;
  // 溜めた後に箇所を解除して入力を空にし、入力欄が画面にある間に溜めたときだけフォーカスを移す
  const showAdded = ({ count, away }: { count: number | null; away: boolean }): void => {
    const update = (): void => {
      setLoc(null);
      setForm({ body: "", status: "saved", count, detail: null });
    };
    if (away) {
      update();
      return;
    }
    flushSync(update);
    focusAfterAdded({ form: sendForm.current, target: focusTarget });
  };
  // 音声入力（録音・文字起こし・レビュー中に溜める）。向けた先が変わっても録音は続ける
  const voice = useVoiceInput({
    key: `${id}#${loc === null ? "" : JSON.stringify(loc)}`,
    destination: { target: id, loc },
    view,
    label: `${nameOf(id)} へのコメント`,
    body: text,
    onBodyChange: (next) => {
      setForm({ body: next, status: "idle", count: null, detail: null });
      saveDraft({ draft: { target: id, loc, thread: null, body: next }, now: true });
    },
    getSelection: () => {
      const field = document.querySelector<HTMLTextAreaElement>(`form[data-id="${CSS.escape(id)}"] textarea`);
      return { start: field?.selectionStart ?? text.length, end: field?.selectionEnd ?? text.length };
    },
    onAdded: (added) => {
      saveDraft({ draft: { target: id, loc, thread: null, body: "" }, now: true });
      showAdded(added);
    },
  });
  return (
    <div ref={host} className={classes.comments}>
      <SendForm
        formRef={sendForm}
        target={id}
        targetName={nameOf(id)}
        loc={loc}
        body={text}
        status={voice.status === "idle" ? form.status : voice.status}
        count={form.count}
        detail={voice.status === "idle" ? form.detail : voice.detail}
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
        open={formOpen}
        onToggleOpen={(next) => { writePrefs({ commentFormClosed: next ? null : true }); }}
        onInput={(next) => {
          voice.clearResult();
          setForm({ body: next, status: "idle", count: null, detail: null });
          saveDraft({ draft: { target: id, loc, thread: null, body: next } });
        }}
        onClearLoc={() => { setLoc(null); }}
        onCopyBody={(value) => { void navigator.clipboard.writeText(value); }}
        onBlur={(value) => { saveDraft({ draft: { target: id, loc, thread: null, body: value }, now: true }); }}
        onSubmit={({ target, loc: location, body: value }) => {
          setForm((current) => ({ ...current, status: "saving" }));
          flight.run({ task: () => add.mutateAsync(
            { target, loc: location, body: value },
            {
              onSuccess: (result) => { showAdded({ count: (result as { count?: number }).count ?? null, away: false }); },
              onError: (error) => { setForm((current) => ({ ...current, status: "failed", detail: error instanceof AppError ? error.message : null })); },
            },
          ) });
        }}
      />
      {entry === null ? null : (
        <SelectionComment
          anchor={entry.anchor}
          area={entry.area}
          onOpen={() => {
            attachLoc(entry.loc);
          }}
          onSearch={() => {
            searchQuote(entry.loc.quote);
          }}
          onClose={() => { setEntry(null); }}
        />
      )}
    </div>
  );
};

export const DetailReviewComments = ({ id, view, titles, changeSets, index, onOpenItem, onOpenChangeSet }: DetailReviewCommentsProps) => {
  const comments = useQuery(commentsQuery());
  const body = comments.data?.status === 200 ? (comments.data.data as { items?: ReviewItem[] }) : undefined;
  // 案の選択は案のカードに出すので、レビュー中のコメントの一覧と件数から除く
  const items = (body?.items ?? NO_ITEMS).filter((item) => item.target === id && item.thread === null && !isChoice(item));
  const host = useRef<HTMLDivElement>(null);
  const prefs = usePrefs();
  const { nameOf } = useTargetNames();
  const order = prefs.reviewOrder === "oldest" ? "oldest" : "newest";
  const add = useAddComment();
  const update = useUpdateComment();
  const remove = useRemoveComment();
  const flight = useSingleFlight();
  const [removed, setRemoved] = useState<ReviewItem[]>([]);
  // 書き換えている行。録音していた入力欄を開くと、録音していた書き込みへ切り替わる
  const { editing, startEditing, changeBody, failEditing, stopEditing } = useReviewEditing({ view: view, items });
  const [opened, setOpened] = useState<Record<string, boolean>>({});

  // 書き換えを描き終えてから、その行の要素へフォーカスを移す（行の修正・入力欄・元に戻す）
  const focusAfter = ({ update, selector }: { update: () => void; selector: string }): void => {
    flushSync(update);
    host.current?.querySelector<HTMLElement>(selector)?.focus();
  };
  const shown = [...items, ...removed.map((item) => ({ ...item, gone: true as const }))].sort((a, b) => (order === "newest" ? commentNumber(b.id) - commentNumber(a.id) : commentNumber(a.id) - commentNumber(b.id)));
  // 修正の入力の音声入力（押した終え方で書き込みを修正するか、挿入だけ）。コメントの入力とは別の入力欄で、画面で同時に 1 つだけ録音する
  const editVoice = useVoiceInput({
    key: `review:${editing?.id ?? ""}`,
    destination: { review: editing?.id ?? "", thread: null, target: id },
    view,
    label: `${nameOf(id)} へのコメントの修正`,
    body: editing?.body ?? "",
    onBodyChange: changeBody,
    getSelection: () => {
      const field = host.current?.querySelector<HTMLTextAreaElement>(`[data-comment="${CSS.escape(editing?.id ?? "")}"] form[data-part="edit"] textarea`);
      const length = editing?.body.length ?? 0;
      return { start: field?.selectionStart ?? length, end: field?.selectionEnd ?? length };
    },
    onEdited: () => {
      // 「修正」で閉じたときと同じく、行を閉じてその行の「修正」のボタンへフォーカスを移す
      if (editing !== null) focusAfter({ update: stopEditing, selector: `[data-focus="edit:${editing.id}"]` });
    },
  });
  return (
    <div ref={host} data-review-comments="" className={classes.review}>
      {shown.length === 0 ? (
        <section className={classes.section}>
          <h3 className={classes.heading}>レビュー中のコメント</h3>
          <p className={classes.empty}>レビュー中のコメントはありません。</p>
        </section>
      ) : (
        <section className={classes.section}>
          <div className={classes.reviewHead}>
            <h3 className={classes.heading2}>レビュー中のコメント</h3>
            {shown.length >= 2 ? (
              <Button variant="subtle" aria-label={`コメントの並び: ${order === "newest" ? "新しい順" : "古い順"}`} onClick={() => { writePrefs({ reviewOrder: order === "newest" ? "oldest" : null }); }}>
                {order === "newest" ? "新しい順" : "古い順"}
                <Icon name="updown" />
              </Button>
            ) : null}
          </div>
          <ul className={classes.list}>
            {shown.map((item) => {
              const label = reviewLabelOf(nameOf)(item);
              if ("gone" in item) {
                return (
                  <li key={item.id} className={classes.item}>
                    <span role="status" className={classes.label}>コメントを削除しました。</span>
                    <PendingButton variant="subtle" data-focus={`undo:${item.id}`} pending={add.isPending && add.variables.id === item.id} disabled={flight.running} onClick={() => { flight.run({ task: () => add.mutateAsync({ id: item.id, created: item.created, target: item.target, loc: item.loc, body: item.body }, { onSuccess: () => { focusAfter({ update: () => { setRemoved((current) => current.filter((one) => one.id !== item.id)); }, selector: `[data-focus="edit:${item.id}"]` }); } }) }); }}>
                      <Icon name="undo" />
                      元に戻す
                    </PendingButton>
                  </li>
                );
              }
              return (
                <li key={item.id} data-comment={item.id} className={classes.item2}>
                  <div className={classes.itemHead}>
                    <span className={classes.label}>{item.loc === null ? "" : locationLabel(item.loc)}</span>
                    {editing?.id === item.id ? null : (
                      <>
                        <ActionIcon variant="subtle" aria-label={`${label}を修正`} data-tooltip="修正" data-focus={`edit:${item.id}`} onClick={() => { focusAfter({ update: () => { startEditing(item.id); }, selector: `[data-comment="${item.id}"] textarea` }); }}>
                          <Icon name="edit" />
                        </ActionIcon>
                        <PendingButton variant="subtle" className={classes.iconButton} aria-label={`${label}を削除`} data-tooltip="削除" pending={remove.isPending && remove.variables === item.id} disabled={flight.running} onClick={() => { flight.run({ task: () => remove.mutateAsync(item.id, { onSuccess: () => { flushSync(() => { setRemoved((current) => [...current, item]); }); } }), after: () => { host.current?.querySelector<HTMLElement>(`[data-focus="undo:${item.id}"]`)?.focus(); } }); }}>
                          <Icon name="trash" />
                        </PendingButton>
                      </>
                    )}
                  </div>
                  {editing?.id === item.id ? (
                    <ReviewEditForm
                      id={item.id}
                      label={label}
                      body={editing.body}
                      error={editing.error}
                      saving={update.isPending}
                      voice={editVoice.voice}
                      voiceReason={editVoice.voiceReason}
                      elapsed={editVoice.elapsed}
                      levels={editVoice.levels}
                      finishing={editVoice.finishing}
                      voiceStatus={editVoice.status}
                      voiceDetail={editVoice.detail}
                      onBodyChange={(next) => {
                        editVoice.clearResult();
                        changeBody(next);
                      }}
                      onVoiceStart={() => void editVoice.onVoiceStart()}
                      onVoiceCancel={editVoice.onVoiceCancel}
                      onVoicePause={editVoice.onVoicePause}
                      onVoiceResume={editVoice.onVoiceResume}
                      onVoiceDone={(finish) => void editVoice.onVoiceDone(finish)}
                      onVoiceBlocked={editVoice.onVoiceBlocked}
                      onCancel={() => {
                        focusAfter({ update: stopEditing, selector: `[data-focus="edit:${item.id}"]` });
                      }}
                      onSubmit={({ id: target, body }) => {
                        flight.run({ task: () => update.mutateAsync({ id: target, body }, { onSuccess: () => { focusAfter({ update: stopEditing, selector: `[data-focus="edit:${target}"]` }); }, onError: (error) => { failEditing({ id: target, body, error: error instanceof AppError ? error.message : "サーバーが止まっています。再起動してから修正してください。" }); } }) });
                      }}
                    />
                  ) : (
                    <ReviewBodyFold id={item.id} label={label} body={item.body ?? ""} titles={titles} index={index} changeSets={changeSets} focus="detail-" open={opened[item.id] ?? false} onToggle={({ id: target, open }) => { setOpened((current) => ({ ...current, [target]: open })); }} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet}>
                      {({ body: content, toggle }) => (
                        <>
                          {content}
                          {toggle === null ? null : <div className={classes.moreRow}>{toggle}</div>}
                        </>
                      )}
                    </ReviewBodyFold>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
};
