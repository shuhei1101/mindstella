// スレッドの書き込み（部品設計『スレッドの書き込み.tsx』）。利用者と AI の書き込み・クローズとオープンへの戻しの記録・レビュー中の書き込みのどれか 1 つを出す
import { ActionIcon } from "@mantine/core";
import { useState, type ComponentProps } from "react";

import { ReviewEditForm } from "@/features/comments/shared/review-edit-form";
import { AUTHOR_LABELS, PendingMark } from "@/features/comments/shared/thread-state";
import { Icon, type IconName } from "@/shared/components/icon";
import { PostBody } from "@/shared/components/post-body";
import { ReviewBodyFold } from "@/shared/components/review-body-fold";
import type { VoiceProps } from "@/shared/components/send-form";
import type { VoiceFinish } from "@/shared/core/voice";
import { targetLabel } from "@/shared/core/edits";
import { reviewLabelOf, type ReviewItem, type ThreadEvent, type ThreadPostData } from "@/shared/core/comments";
import { formatJst } from "@/shared/core/format";
import type { LookupTitle } from "@/shared/core/post-links";
import type { RecordIndex } from "@/shared/core/records";
import type { LookupThread, OpenThread } from "@/shared/core/thread-ids";
import type { VoiceStatus } from "@/shared/hooks/use-voice-input";
import { PendingButton } from "@/shared/components/pending-button";

import classes from "./thread-post.module.css";

/** 状態の記録と保持の記録の、マーカー・文言・理由の読み上げの名前 */
const EVENT_LABELS = {
  closed: { icon: "check", label: "クローズにしました", reason: "クローズにした理由" },
  reopened: { icon: "undo", label: "オープンに戻しました", reason: "オープンに戻した理由" },
  keep: { icon: "keep", label: "保持しました", reason: "保持した理由" },
} as const satisfies Record<ThreadEvent["kind"] | "keep", { icon: IconName; label: string; reason: string }>;

/** 並びに出す記録 1 件（状態の記録か保持の記録） */
type TimelineRecord = Omit<ThreadEvent, "kind"> & { kind: keyof typeof EVENT_LABELS };

type ThreadPostProps = Pick<VoiceProps, "voice" | "voiceReason" | "elapsed" | "levels" | "finishing"> & {
  post?: ThreadPostData | null;
  event?: TimelineRecord | null;
  pending?: ReviewItem | null;
  titles?: LookupTitle;
  /** 書き込みの向け先の名前。省くと、一覧を参照しない名前にする */
  nameOf?: (target: string) => string;
  changeSets?: LookupTitle;
  /** 記録にあるスレッドの引き方（本文のスレッドの ID と書き込みの ID のボタン） */
  threadTitles?: LookupThread | null;
  onOpenThread?: OpenThread;
  /** 記録の索引（本文の項目の ID のツールチップ） */
  index?: RecordIndex | null;
  editing?: boolean;
  /** 修正・削除の応答を受けてレビュー中の書き込みを再読み込みし終えるまでか */
  busy?: boolean;
  editError?: string | null;
  editBody?: string | null;
  open?: boolean;
  /** 修正の入力の音声入力の結果 */
  voiceStatus?: VoiceStatus;
  voiceDetail?: string | null;
  onOpenItem?: (id: string) => void;
  onEditStart?: (id: string) => void;
  onEditSubmit?: (input: { id: string; body: string }) => void;
  onEditCancel?: (id: string) => void;
  /** 修正の入力の中身を書き換えた */
  onEditInput?: (input: { id: string; body: string }) => void;
  onEditVoiceStart?: () => void;
  onEditVoiceCancel?: () => void;
  onEditVoicePause?: () => void;
  onEditVoiceResume?: () => void;
  onEditVoiceDone?: (finish: VoiceFinish) => void;
  onEditVoiceBlocked?: () => void;
  onRemove?: (id: string) => void;
  onOpenChangeSet?: (id: string) => void;
  onToggle?: (input: { id: string; open: boolean }) => void;
  /** 送信した書き込みの本文を 5 行までに畳むか（スレッドの最新以外の書き込み） */
  fold?: boolean;
};

const noop = (): void => undefined;

/** 状態の記録（枠の無い 1 行に、作成者・したこと・日時と、あれば 5 行までに畳む理由） */
const EventItem = ({ event, fold }: { event: TimelineRecord; fold: Omit<ComponentProps<typeof ReviewBodyFold>, "id" | "label" | "body" | "children"> }) => {
  const { icon, label, reason } = EVENT_LABELS[event.kind];
  return (
    <article data-event={event.kind} data-author={event.author} className={classes.event}>
      <div data-part="event-line" className={classes.eventLine}>
        <Icon name={icon} />
        <span>{`${event.author === "ai" ? "AI が" : "あなたが"}${label}`}</span>
        <time dateTime={event.created}>{formatJst(event.created)}</time>
      </div>
      {event.reason === null ? null : (
        <div data-part="reason" className={classes.reason}>
          <ReviewBodyFold {...fold} id={`${event.kind}-${event.created}`} label={reason} body={event.reason}>
            {({ body: content, toggle }) => (
              <>
                {content}
                {toggle === null ? null : (
                  <div data-part="more-row" className={classes.moreRow}>
                    {toggle}
                  </div>
                )}
              </>
            )}
          </ReviewBodyFold>
        </div>
      )}
    </article>
  );
};

export const ThreadPost = ({
  post = null,
  event = null,
  pending = null,
  nameOf = targetLabel,
  titles,
  changeSets,
  threadTitles = null,
  onOpenThread,
  index = null,
  editing = false,
  busy = false,
  editError = null,
  editBody = null,
  open = false,
  voice = "idle",
  voiceReason = null,
  finishing,
  elapsed = 0,
  levels = [],
  voiceStatus = "idle",
  voiceDetail = null,
  onOpenItem,
  onEditStart = noop,
  onEditSubmit = noop,
  onEditCancel = noop,
  onEditInput = noop,
  onEditVoiceStart,
  onEditVoiceCancel,
  onEditVoicePause,
  onEditVoiceResume,
  onEditVoiceDone,
  onEditVoiceBlocked,
  onRemove = noop,
  onOpenChangeSet,
  onToggle = noop,
  fold = false,
}: ThreadPostProps) => {
  // 畳んだ送信した書き込みと記録の理由の開閉（使用する側が `open` を引き渡さないときは部品が覚える）
  const [postOpenState, setPostOpen] = useState(false);
  const postOpen = open || postOpenState;
  if (event !== null) {
    return <EventItem event={event} fold={{ titles, index, changeSets, threadTitles, onOpenThread, onOpenItem, onOpenChangeSet, open: postOpen, onToggle: ({ id, open: next }) => { setPostOpen(next); onToggle({ id, open: next }); } }} />;
  }
  if (pending !== null) {
    const label = reviewLabelOf(nameOf)(pending);
    return (
      <article data-author="user" data-comment={pending.id} className={classes.pending}>
        <div className={classes.head}>
          <span data-part="author" className={classes.author}>{AUTHOR_LABELS.user}</span>
          <PendingMark />
          <span className={classes.pendingMark} />
          {editing ? null : (
            <>
              <ActionIcon variant="subtle" aria-label={`${label}を修正`} data-tooltip="修正" data-focus={`edit:${pending.id}`} disabled={busy} onClick={() => { onEditStart(pending.id); }}>
                <Icon name="edit" />
              </ActionIcon>
              <PendingButton variant="subtle" className={classes.iconButton} aria-label={`${label}を削除`} data-tooltip="削除" pending={busy} onClick={() => { onRemove(pending.id); }}>
                <Icon name="trash" />
              </PendingButton>
            </>
          )}
        </div>
        {editing ? (
          <ReviewEditForm
            id={pending.id}
            label={label}
            body={editBody ?? pending.body ?? ""}
            error={editError}
            saving={busy}
            voice={voice}
            voiceReason={voiceReason}
            finishing={finishing}
            elapsed={elapsed}
            levels={levels}
            voiceStatus={voiceStatus}
            voiceDetail={voiceDetail}
            onBodyChange={(body) => { onEditInput({ id: pending.id, body }); }}
            onSubmit={onEditSubmit}
            onCancel={onEditCancel}
            onVoiceStart={onEditVoiceStart}
            onVoiceCancel={onEditVoiceCancel}
            onVoicePause={onEditVoicePause}
            onVoiceResume={onEditVoiceResume}
            onVoiceDone={onEditVoiceDone}
            onVoiceBlocked={onEditVoiceBlocked}
          />
        ) : (
          <ReviewBodyFold id={pending.id} label={label} body={pending.body ?? ""} titles={titles} index={index} changeSets={changeSets} open={open} onToggle={onToggle} onOpenChangeSet={onOpenChangeSet} onOpenItem={onOpenItem}>
            {({ body: content, toggle }) => (
              <>
                {content}
                {toggle === null ? null : (
                  <div data-part="more-row" className={classes.moreRow}>
                    {toggle}
                  </div>
                )}
              </>
            )}
          </ReviewBodyFold>
        )}
      </article>
    );
  }
  if (post === null) throw new Error("ThreadPost には post・event・pending のどれか 1 つを渡す");
  return (
    <article data-author={post.author} data-post-id={post.id} tabIndex={-1} className={classes.post}>
      <div className={classes.head}>
        <span data-part="author" className={classes.author}>{AUTHOR_LABELS[post.author]}</span>
        <time dateTime={post.created} className={classes.time}>
          {formatJst(post.created)}
        </time>
      </div>
      {fold ? (
        <ReviewBodyFold id={post.id} label={`${post.id} の書き込み`} body={post.body} titles={titles} index={index} changeSets={changeSets} open={postOpen} onToggle={({ id, open: next }) => { setPostOpen(next); onToggle({ id, open: next }); }} onOpenChangeSet={onOpenChangeSet} onOpenItem={onOpenItem} threadTitles={threadTitles} onOpenThread={onOpenThread}>
          {({ body: content, toggle }) => (
            <>
              {content}
              {toggle === null ? null : (
                <div data-part="more-row" className={classes.moreRow}>
                  {toggle}
                </div>
              )}
            </>
          )}
        </ReviewBodyFold>
      ) : (
        <PostBody body={post.body} titles={titles} index={index} changeSets={changeSets} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet} threadTitles={threadTitles} onOpenThread={onOpenThread} />
      )}
    </article>
  );
};
