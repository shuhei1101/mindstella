// スレッド（画面設計『スレッド.tsx』）。書き込みと状態の変更を書き込んだ順に並べ、下端で返信を溜め、上端でクローズとオープンへの戻しをする
import { Button } from "@mantine/core";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { ReplyForm, type ReplyStatus } from "@/features/comments/shared/reply-form";
import { ThreadPost } from "@/features/comments/shared/thread-post";
import { ThreadState } from "@/features/comments/shared/thread-state";
import type { CommentData } from "@/features/comments/shared/use-comment-data";
import { useMarkThreadSeen, useSetThreadStatus } from "@/features/comments/shared/use-threads";
import { Icon } from "@/shared/components/icon";
import { focusAfterAdded } from "@/shared/components/send-form";
import { AppError } from "@/shared/core/app-error";
import { commentNumber, hasUnseen, reviewLabelOf, threadTimeline, threadTitle, type ReviewItem } from "@/shared/core/comments";
import { isClaudeMdTarget } from "@/shared/core/edits";
import { useAddComment, useRemoveComment, useSaveDraft, useUpdateComment } from "@/shared/hooks/use-comments";
import { useReviewEditing } from "@/shared/hooks/use-review-editing";
import { useVoiceInput } from "@/shared/hooks/use-voice-input";
import { showLocation } from "@/shared/stores/location-highlight-store";
import { useFocusAfterAddTarget } from "@/shared/stores/prefs-store";
import { useRecordLookup } from "@/shared/hooks/use-record-lookup";
import { useThreadLinks } from "@/shared/hooks/use-thread-links";
import { hasOpenTip } from "@/shared/core/term-tips";
import { takeRequestedPost } from "@/shared/core/thread-ids";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";
import { ThreadTitle } from "@/shared/components/thread-title";
import { PendingButton } from "@/shared/components/pending-button";

import classes from "./thread-view.module.css";

type ThreadViewProps = {
  /** 開くスレッドの ID（まだ送信していない新規スレッドはコメントの ID） */
  id: string;
  data: CommentData;
  onBack: () => void;
  /** クローズにできたとき（一覧へ戻るのは使用する側） */
  onClosed: () => void;
  onOpenItem: (id: string) => void;
  onOpenChangeSet: (id: string) => void;
};

/** 失敗の理由（届かなければ null） */
const detailOf = (error: unknown): string | null => (error instanceof AppError ? error.message : null);

// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
export const ThreadView = ({ id, data, onBack, onClosed, onOpenItem, onOpenChangeSet }: ThreadViewProps) => {
  const { threads, items, drafts, titles, nameOf, canOpen, changeSets, index } = data;
  const thread = threads.find((one) => one.id === id) ?? null;
  const pendingNew = thread === null ? (items.find((item) => item.id === id && item.thread === null) ?? null) : null;
  const replies = items.filter((item) => item.thread === id);
  const markSeen = useMarkThreadSeen();
  const threadLinks = useThreadLinks();
  const record = useRecordLookup({ index, onOpenItem });
  const setStatus = useSetThreadStatus();
  // 「保持」の付与と解除（待つ間の表示を「状態を変える」と分けるため、別に持つ）
  const setKeep = useSetThreadStatus();
  const addComment = useAddComment();
  const focusTarget = useFocusAfterAddTarget();
  // 溜めた後にフォーカスを移す、返信の入力の form
  const replyForm = useRef<HTMLFormElement>(null);
  const updateComment = useUpdateComment();
  const removeComment = useRemoveComment();
  const flight = useSingleFlight();
  const saveDraft = useSaveDraft();
  // 開いている間に既読を呼んだスレッド（失敗して再読み込みしても、開いている間は呼び直さない）
  const seenCalled = useRef(new Set<string>());
  useEffect(() => {
    if (thread === null || !hasUnseen(thread) || seenCalled.current.has(thread.id)) return;
    seenCalled.current.add(thread.id);
    markSeen.mutate(thread.id);
  }, [thread, markSeen]);
  const draft = drafts.find((one) => one.thread === id && one.target === null)?.body ?? "";
  const [reply, setReply] = useState<{ body: string; status: ReplyStatus; count: number | null; detail: string | null }>({ body: draft, status: "idle", count: null, detail: null });
  // 溜めた後に入力を空にし、入力欄が画面にある間に溜めたときだけフォーカスを移す
  const showAdded = ({ count, away }: { count: number | null; away: boolean }): void => {
    const saved = { body: "", status: "saved" as const, count, detail: null };
    if (away) {
      setReply(saved);
      return;
    }
    flushSync(() => { setReply(saved); });
    focusAfterAdded({ form: replyForm.current, target: focusTarget });
  };
  // 音声入力（録音・文字起こし・レビュー中に溜める）。開くスレッドが変わっても録音は続ける
  const voice = useVoiceInput({
    key: `thread:${id}`,
    destination: { thread: id },
    view: "thread",
    label: `${id} への返信`,
    body: reply.body,
    onBodyChange: (next) => {
      setReply({ body: next, status: "idle", count: null, detail: null });
      saveDraft({ draft: { target: null, loc: null, thread: id, body: next }, now: true });
    },
    getSelection: () => {
      const field = document.querySelector<HTMLTextAreaElement>('form[data-part="reply"] textarea');
      return { start: field?.selectionStart ?? reply.body.length, end: field?.selectionEnd ?? reply.body.length };
    },
    onAdded: (added) => {
      saveDraft({ draft: { target: null, loc: null, thread: id, body: "" }, now: true });
      showAdded(added);
    },
  });
  // 状態か「保持」を変えられなかったことと理由（次に「状態を変える」か「保持」を押すと削除する）
  const [statusError, setStatusError] = useState<{ summary: string; detail: string | null } | null>(null);
  // 書き換えている行。録音していた入力欄を開くと、録音していた書き込みへ切り替わる
  const { editing, startEditing, changeBody, failEditing, stopEditing } = useReviewEditing({ view: "thread", items });
  const editingItem = editing === null ? null : (items.find((one) => one.id === editing.id) ?? null);
  // 修正の入力を閉じ、描き終えてからその書き込みの「修正」のアイコンへフォーカスを移す（詳細パネルと同じ行き先）
  const closeEditing = (target: string): void => {
    flushSync(stopEditing);
    document.querySelector<HTMLElement>(`[data-focus="edit:${CSS.escape(target)}"]`)?.focus();
  };
  // 修正の入力の音声入力（押した終え方で書き込みを修正するか、挿入だけ）。返信の入力とは別の入力欄で、画面で同時に 1 つだけ録音する
  const editVoice = useVoiceInput({
    key: `review:${editing?.id ?? ""}`,
    destination: { review: editing?.id ?? "", thread: editingItem?.thread ?? null, target: editingItem?.target ?? null },
    view: "thread",
    label: editingItem === null ? "" : `${reviewLabelOf(nameOf)(editingItem)}の修正`,
    body: editing?.body ?? "",
    onBodyChange: changeBody,
    getSelection: () => {
      const field = document.querySelector<HTMLTextAreaElement>(`[data-comment="${CSS.escape(editing?.id ?? "")}"] form[data-part="edit"] textarea`);
      const length = editing?.body.length ?? 0;
      return { start: field?.selectionStart ?? length, end: field?.selectionEnd ?? length };
    },
    onEdited: () => {
      if (editing !== null) closeEditing(editing.id);
    },
  });
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const [removed, setRemoved] = useState<ReviewItem[]>([]);
  // オープンに戻した後、再描画した「状態を変える」へフォーカスを戻すか
  const focusStatusButton = useRef(false);
  const statusButton = useRef<HTMLButtonElement>(null);
  // 「保持」を変えた後、押せるようになった「保持」へフォーカスを戻すか
  const focusKeepButton = useRef(false);
  const keepButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  // 開いたときに見出しへフォーカスを移す（パネルが Esc を受ける）。書き込みがあれば、描いた後に最新の書き込みへ移す
  useEffect(() => {
    heading.current?.focus();
  }, []);
  const list = useRef<HTMLOListElement>(null);
  // 開いた直後に 1 回だけ、最新の送信した書き込みの先頭を並びの上端に合わせ、その書き込みへフォーカスを移す
  const latestPostId = thread === null ? null : (thread.posts.at(-1)?.id ?? null);
  // 書き込みの ID のリンクで開いたときは、その書き込みへ移す処理（`revealPost`）に任せ、最新の書き込みへ移さない
  const [openedForPost] = useState(() => takeRequestedPost(id));
  const movedToLatest = useRef(openedForPost !== null);
  useEffect(() => {
    const element = list.current;
    if (movedToLatest.current || element === null || latestPostId === null) return undefined;
    const article = element.querySelector<HTMLElement>(`article[data-post-id="${latestPostId}"]`);
    if (article === null) return undefined;
    movedToLatest.current = true;
    // 最新の書き込みの先頭を並びの上端に合わせる（その位置が一番下を超えるときは一番下）。最新の書き込みが最初の書き込みなら、並びの一番上のまま
    const place = (): void => {
      const first = element.querySelector("article[data-post-id]") === article;
      element.scrollTop = first ? 0 : Math.min(article.offsetTop - element.offsetTop, element.scrollHeight - element.clientHeight);
    };
    let placed = false;
    // 監視を始めた後にカーソルを動かしたか
    let pointerMoved = false;
    const startedAt = performance.now();
    const listening = new AbortController();
    // フォント・本文・図の描画と折りたたみで書き込みの高さが変わったら、同じ位置へ合わせ直す（ResizeObserver を持たない環境では合わせ直さない）
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
      if (!placed) return;
      // カーソルを動かして開いたツールチップは、並びを動かすと閉じるため、合わせ直しを終える
      if (pointerMoved && hasOpenTip(element)) observer?.disconnect();
      else place();
    }) : null;
    // 合わせ直す間は、高さが変わったときのブラウザのスクロールの位置の調整を止める（調整は、上の通知より前に並びを動かす）
    element.style.overflowAnchor = "none";
    const stop = (): void => {
      listening.abort();
      observer?.disconnect();
      element.style.overflowAnchor = "";
    };
    // 利用者が画面を操作した後は合わせ直さない。スレッドを開いた操作（監視を始める前のイベント）は数えない
    const onOperate = (event: Event): void => {
      if (event.timeStamp >= startedAt) stop();
    };
    for (const name of ["wheel", "touchstart", "pointerdown", "keydown"] as const) document.addEventListener(name, onOperate, { capture: true, passive: true, signal: listening.signal });
    document.addEventListener("pointermove", () => { pointerMoved = true; }, { capture: true, passive: true, signal: listening.signal });
    for (const row of element.children) observer?.observe(row);
    // 外枠が開いたときに見出しへ移すフォーカスの後に移す
    const frame = requestAnimationFrame(() => {
      place();
      placed = true;
      article.focus({ preventScroll: true });
    });
    return () => {
      cancelAnimationFrame(frame);
      stop();
    };
  }, [latestPostId]);
  const closed = thread?.status === "closed";
  // オープンに戻してスレッドを再読み込みし終え、押せるようになった「状態を変える」へフォーカスを戻す
  useEffect(() => {
    if (!focusStatusButton.current || closed || setStatus.isPending) return;
    focusStatusButton.current = false;
    statusButton.current?.focus();
  }, [closed, setStatus.isPending]);
  // 「保持」の応答を受け終え、押せるようになった「保持」へフォーカスを戻す
  useEffect(() => {
    if (!focusKeepButton.current || setKeep.isPending) return;
    focusKeepButton.current = false;
    keepButton.current?.focus();
  }, [setKeep.isPending]);
  const kept = thread?.keep ?? null;
  const nextStatus = closed ? "open" : "closed";
  const actionLabel = closed ? "オープンに戻す" : "クローズにする";
  const submitStatus = (): void => {
    if (thread === null) return;
    setStatusError(null);
    flight.run({ task: () => setStatus.mutateAsync(
      { id: thread.id, status: nextStatus, reason: null },
      {
        onSuccess: () => {
          if (nextStatus === "closed") {
            onClosed();
            return;
          }
          focusStatusButton.current = true;
        },
        onError: (error) => {
          setStatusError({ summary: closed ? "オープンに戻せませんでした。" : "クローズにできませんでした。", detail: detailOf(error) });
        },
      },
    ) });
  };
  const submitKeep = (): void => {
    if (thread === null) return;
    setStatusError(null);
    focusKeepButton.current = true;
    flight.run({ task: () => setKeep.mutateAsync(
      { id: thread.id, status: kept === null ? "keep" : "open", reason: null },
      {
        onError: (error) => {
          setStatusError({ summary: kept === null ? "保持できませんでした。" : "保持を解除できませんでした。", detail: detailOf(error) });
        },
      },
    ) });
  };
  const submitReply = ({ thread: target, body }: { thread: string; body: string }): void => {
    setReply((current) => ({ ...current, status: "saving" }));
    flight.run({ task: () => addComment.mutateAsync(
      { target: null, loc: null, thread: target, body },
      {
        onSuccess: (result) => { showAdded({ count: (result as { count?: number }).count ?? null, away: false }); },
        onError: (error) => {
          setReply((current) => ({ ...current, status: "failed", detail: detailOf(error) }));
        },
      },
    ) });
  };
  const pendingPost = (item: ReviewItem) => (
    <li key={item.id}>
      <ThreadPost
        pending={item}
        titles={titles}
        nameOf={nameOf}
        index={index}
        changeSets={changeSets}
        editing={editing?.id === item.id}
        busy={(updateComment.isPending && updateComment.variables.id === item.id) || (removeComment.isPending && removeComment.variables === item.id)}
        editError={editing?.id === item.id ? editing.error : null}
        editBody={editing?.id === item.id ? editing.body : null}
        voice={editVoice.voice}
        voiceReason={editVoice.voiceReason}
        elapsed={editVoice.elapsed}
        levels={editVoice.levels}
        finishing={editVoice.finishing}
        voiceStatus={editVoice.status}
        voiceDetail={editVoice.detail}
        onEditInput={({ body }) => {
          editVoice.clearResult();
          changeBody(body);
        }}
        onEditVoiceStart={() => void editVoice.onVoiceStart()}
        onEditVoiceCancel={editVoice.onVoiceCancel}
        onEditVoicePause={editVoice.onVoicePause}
        onEditVoiceResume={editVoice.onVoiceResume}
        onEditVoiceDone={(finish) => void editVoice.onVoiceDone(finish)}
        onEditVoiceBlocked={editVoice.onVoiceBlocked}
        open={opened[item.id] ?? false}
        onOpenItem={onOpenItem}
        onOpenChangeSet={onOpenChangeSet}
        onEditStart={startEditing}
        onEditCancel={stopEditing}
        onEditSubmit={({ id: target, body }) => {
          flight.run({ task: () => updateComment.mutateAsync(
            { id: target, body },
            {
              onSuccess: () => {
                closeEditing(target);
              },
              onError: (error) => {
                failEditing({ id: target, body, error: detailOf(error) ?? "サーバーが止まっています。再起動してから修正してください。" });
              },
            },
          ) });
        }}
        onRemove={(target) => {
          flight.run({ task: () => removeComment.mutateAsync(target, { onSuccess: () => { setRemoved((current) => [...current, item]); } }) });
        }}
        onToggle={({ id: target, open }) => {
          setOpened((current) => ({ ...current, [target]: open }));
        }}
      />
    </li>
  );
  const title = thread === null ? ((pendingNew?.body ?? "").split("\n")[0] ?? "") : threadTitle(thread);
  return (
    <div className={classes.view}>
      <div className={classes.header}>
        <Button variant="subtle" aria-label="一覧へ戻る" data-tooltip="一覧へ戻る" className={classes.back} onClick={onBack}>
          <Icon name="back" />
          <span className={classes.backLabel}>一覧へ戻る</span>
        </Button>
        <span className={classes.label} />
        {thread === null || closed ? null : (
          <PendingButton ref={keepButton} variant="default" aria-pressed={kept !== null} className={classes.keep} pending={setKeep.isPending} disabled={setStatus.isPending} onClick={submitKeep}>
            <Icon name="keep" />
            保持
          </PendingButton>
        )}
        {thread === null ? null : (
          <PendingButton ref={statusButton} variant="default" className={classes.status} pending={setStatus.isPending} disabled={setKeep.isPending} onClick={submitStatus}>
            <Icon name={closed ? "undo" : "check"} />
            {actionLabel}
          </PendingButton>
        )}
      </div>
      {statusError !== null && thread !== null ? (
        <p role="alert" className={classes.error}>
          <Icon name="alert" />
          <span>{`${statusError.summary}${statusError.detail ?? "サーバーが止まっています。再起動してから押してください。"}`}</span>
        </p>
      ) : null}
      <div className={classes.headingRow}>
        <h2 ref={heading} tabIndex={-1} className={classes.title}>
          <ThreadState status={thread === null ? "pending" : thread.status} />
          <ThreadTitle title={title} lookup={record.lookup} onOpen={record.onOpen} />
        </h2>
        {thread?.target === null || thread?.target === undefined ? null : !canOpen(thread.target) ? (
          // 適用されている一覧に無い CLAUDE.md は開けない
          <span className={classes.target}>
            <span className={classes.targetId}>{nameOf(thread.target)}</span>
          </span>
        ) : (
          <button type="button" className={classes.target} disabled={titles(thread.target) === null && !isClaudeMdTarget(thread.target)} onClick={() => { showLocation({ target: thread.target ?? "", loc: thread.loc }); onOpenItem(thread.target ?? ""); }}>
            <span className={classes.targetId}>{nameOf(thread.target)}</span>
            <span title={titles(thread.target) ?? ""} className={classes.targetTitle}>{titles(thread.target) ?? ""}</span>
          </button>
        )}
        {thread === null || thread.tags.length === 0 ? null : (
          <span data-part="thread-tags" className={classes.threadTags}>
            {thread.tags.map((tag) => (
              <span key={tag}>#{tag}</span>
            ))}
          </span>
        )}
      </div>
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- キーボードでスクロールできるようにする */}
      <ol ref={list} data-scroll-restoration-id={`thread:${id}`} tabIndex={0} aria-label="スレッドの書き込み" className={classes.list}>
        {thread === null
          ? pendingNew === null
            ? null
            : pendingPost(pendingNew)
          : threadTimeline(thread).map((entry) => ("post" in entry ? (
            <li key={entry.post.id}>
              <ThreadPost post={entry.post} fold={entry.post.id !== latestPostId} titles={titles} index={index} changeSets={changeSets} threadTitles={threadLinks.threads} onOpenThread={threadLinks.onOpenThread} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet} />
            </li>
          ) : (
            <li key={`${entry.event.kind}-${entry.event.created}`}>
              <ThreadPost event={entry.event} titles={titles} index={index} changeSets={changeSets} threadTitles={threadLinks.threads} onOpenThread={threadLinks.onOpenThread} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet} />
            </li>
          )))}
        {kept === null ? null : (
          <li>
            <ThreadPost event={{ ...kept, kind: "keep" }} titles={titles} index={index} changeSets={changeSets} threadTitles={threadLinks.threads} onOpenThread={threadLinks.onOpenThread} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet} />
          </li>
        )}
        {[...replies, ...removed.filter((one) => one.thread === id && !replies.some((reply) => reply.id === one.id))]
          .sort((a, b) => commentNumber(a.id) - commentNumber(b.id))
          .map((item) =>
            removed.includes(item) && !replies.includes(item) ? (
              <li key={item.id} className={classes.item}>
                <span role="status" className={classes.label}>
                  コメントを削除しました。
                </span>
                <PendingButton
                  variant="subtle"
                  pending={addComment.isPending && addComment.variables.id === item.id}
                  disabled={flight.running}
                  onClick={() => {
                    flight.run({ task: () => addComment.mutateAsync({ id: item.id, created: item.created, target: item.target, loc: item.loc, thread: item.thread, body: item.body }, { onSuccess: () => { setRemoved((current) => current.filter((one) => one.id !== item.id)); } }) });
                  }}
                >
                  <Icon name="undo" />
                  元に戻す
                </PendingButton>
              </li>
            ) : (
              pendingPost(item)
            ),
          )}
      </ol>
      {thread === null ? (
        <p className={classes.empty}>
          <Icon name="edit" />
          まだ送信していないスレッドです。
        </p>
      ) : closed ? (
        <p className={classes.empty}>
          <Icon name="check" />
          クローズにしたスレッドです。
        </p>
      ) : (
        <ReplyForm
          formRef={replyForm}
          thread={thread.id}
          body={reply.body}
          status={voice.status === "idle" ? reply.status : voice.status}
          count={reply.count}
          detail={voice.status === "idle" ? reply.detail : voice.detail}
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
          onInput={(body) => {
            voice.clearResult();
            setReply({ body, status: "idle", count: null, detail: null });
            saveDraft({ draft: { target: null, loc: null, thread: thread.id, body } });
          }}
          onSubmit={submitReply}
        />
      )}
    </div>
  );
};
