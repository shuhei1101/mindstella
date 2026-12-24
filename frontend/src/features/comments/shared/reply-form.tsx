// 返信の入力（部品設計『返信の入力.tsx』）。スレッドの下端に留める、返信をレビュー中に溜める入力欄と「レビューに追加」のボタン

import { useId, useRef, type KeyboardEvent, type RefObject, type SyntheticEvent } from "react";

import { Icon } from "@/shared/components/icon";
import { fieldHidden, fieldLocked, useVoiceFocus, voiceProgressShown, VoiceButtons, VoiceProgress, VoiceResult, VoiceWave, type VoiceProps } from "@/shared/components/send-form";
import { PendingButton } from "@/shared/components/pending-button";
import type { VoiceFinish } from "@/shared/core/voice";
import fieldStyles from "@/shared/styles/field.module.css";

import classes from "./reply-form.module.css";

/** 返信を溜める状態。idle は結果を出さない */
export type ReplyStatus = "idle" | "saving" | "saved" | "failed" | "sent" | "inserted" | "voice-failed";

/** 本文の最大の文字数（『レビュー中のコメントの追加』の body） */
const COMMENT_BODY_MAX_LENGTH = 10000;

type ReplyFormProps = VoiceProps & {
  thread: string;
  body: string;
  status: ReplyStatus;
  count?: number | null;
  detail?: string | null;
  onSubmit: (input: { thread: string; body: string }) => void;
  /** 部品の form（使用する側が溜めた後のフォーカスを `focusAfterAdded` で移すのに使用する） */
  formRef?: RefObject<HTMLFormElement | null>;
  onInput: (body: string) => void;
  /** 録音を終えたとき（押した終え方） */
  onVoiceDone?: (finish: VoiceFinish) => void;
};

const ReplyResult = ({ status, count, detail }: { status: ReplyStatus; count: number | null; detail: string | null }) => {
  if (status === "saving") {
    // 回るマーカーは「レビューに追加」に重ねるので、結果の行は文言だけ
    return <span>レビューに追加しています</span>;
  }
  if (status === "saved") {
    return (
      <>
        <Icon name="check" className={classes.icon} />
        <span>{`レビューに追加しました（レビュー中 ${String(count ?? 0)} 件）。`}</span>
      </>
    );
  }
  if (status === "failed") {
    return (
      <>
        <Icon name="alert" className={classes.icon2} />
        <span>{`レビューに追加できませんでした。${detail ?? "サーバーが止まっています。再起動してから追加してください。"}`}</span>
      </>
    );
  }
  return null;
};

export const ReplyForm = ({ thread, body, status, count = null, detail = null, voice = "idle", voiceReason = null, elapsed = 0, levels = [], finishing, entered = false, onSubmit, onInput, onVoiceStart, onVoiceCancel, onVoicePause, onVoiceResume, onVoiceDone, onVoiceBlocked, formRef }: ReplyFormProps) => {
  const fieldId = useId();
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const doneRef = useRef<HTMLButtonElement>(null);
  const submitRef = useRef<HTMLButtonElement>(null);
  useVoiceFocus({ voice, field: fieldRef, done: doneRef, submit: submitRef, status });
  const messageId = `${fieldId}-msg`;
  const saving = status === "saving";
  const trySave = (): void => {
    if (saving || body.trim() === "") return;
    onSubmit({ thread, body });
  };
  const handleSubmit = (event: SyntheticEvent<HTMLFormElement>): void => {
    event.preventDefault();
    trySave();
  };
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
      event.preventDefault();
      trySave();
    }
    // Esc は入力のフォーカスを解除するだけにする（使用する側の「一覧へ戻る」へ伝えない）
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      event.currentTarget.blur();
    }
  };
  return (
    <form ref={formRef} noValidate data-part="reply" className={classes.reply} onSubmit={handleSubmit}>
      <label htmlFor={fieldId} className={classes.label}>
        返信
      </label>
      {/* 入力欄と、その右の「レビューに追加」（アイコンだけのボタン）の行。結果は行の下に幅いっぱいで出す */}
      <div className={classes.row}>
        <textarea ref={fieldRef} id={fieldId} name="body" rows={1} maxLength={COMMENT_BODY_MAX_LENGTH} value={body} readOnly={fieldLocked({ saving, voice })} hidden={fieldHidden(voice)} aria-keyshortcuts="Control+Enter" aria-describedby={messageId} className={`${fieldStyles.field} ${classes.textarea}`} onChange={(event) => { onInput(event.target.value); }} onKeyDown={handleKeyDown} />
        <VoiceWave voice={voice} levels={levels} />
        <VoiceButtons doneRef={doneRef} voice={voice} voiceReason={voiceReason} onStart={onVoiceStart} onCancel={onVoiceCancel} onPause={onVoicePause} onResume={onVoiceResume} onBlocked={onVoiceBlocked} finishing={finishing} onDone={(finish) => onVoiceDone?.(finish)} submit={<PendingButton ref={submitRef} type="submit" className={classes.submit} aria-label="レビューに追加" data-tooltip="レビューに追加（Ctrl+Enter）" aria-keyshortcuts="Control+Enter" data-focus="reply-send" pending={saving} aria-disabled={!saving && body.trim() === "" ? true : undefined}>
          <Icon name="comment" />
        </PendingButton>} />
      </div>
      <p id={messageId} role="status" data-failed={status === "failed" || status === "voice-failed" || undefined} className={classes.status}>
        {voiceProgressShown({ voice, failed: status === "failed" || status === "voice-failed" }) ? (
          <VoiceProgress voice={voice} elapsed={elapsed} />
        ) : status === "sent" || status === "inserted" || status === "voice-failed" ? (
          <VoiceResult status={status} detail={detail} entered={entered} />
        ) : (
          <ReplyResult status={status} count={count} detail={detail} />
        )}
      </p>
    </form>
  );
};
