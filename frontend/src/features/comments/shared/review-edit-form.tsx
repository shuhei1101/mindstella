// レビュー中の書き込みの本文をその場で書き換える入力欄と「キャンセル」「修正」（スレッドの書き込みとレビュー中の書き込みの画面と詳細のコメントが使用する）
import { Button, Textarea } from "@mantine/core";
import { useRef, useState, type KeyboardEvent } from "react";

import { Icon } from "@/shared/components/icon";
import { fieldHidden, fieldLocked, VoiceButtons, VoiceProgress, VoiceResult, VoiceWave, useVoiceFocus, voiceProgressShown, type VoiceProps } from "@/shared/components/send-form";
import type { VoiceStatus } from "@/shared/hooks/use-voice-input";
import { PendingButton } from "@/shared/components/pending-button";
import type { VoiceFinish } from "@/shared/core/voice";

import classes from "./review-edit-form.module.css";

type ReviewEditFormProps = VoiceProps & {
  id: string;
  label: string;
  /** 入力欄の中身（使用する側が持つ） */
  body: string;
  error?: string | null;
  saving?: boolean;
  /** 音声入力の結果（`inserted` か `voice-failed`） */
  voiceStatus?: VoiceStatus;
  /** 文字起こしできなかった理由（`voiceStatus` が `voice-failed` のとき） */
  voiceDetail?: string | null;
  onBodyChange: (body: string) => void;
  onSubmit: (input: { id: string; body: string }) => void;
  onCancel: (id: string) => void;
  /** 録音を終えたとき（押した終え方） */
  onVoiceDone?: ((finish: VoiceFinish) => void) | undefined;
};

/** 結果の行の中身（録音中・文字起こし中、修正できなかった理由、文字起こしできなかった理由、残っている録音の案内、音声入力の結果の順に選ぶ） */
const EditMessage = ({ voice, elapsed, message, voiceStatus, voiceDetail }: { voice: NonNullable<VoiceProps["voice"]>; elapsed: number; message: string | null; voiceStatus: VoiceStatus; voiceDetail: string | null }) => {
  if (voiceProgressShown({ voice, failed: message !== null || voiceStatus === "voice-failed" })) {
    return (
      <p role="status" data-part="message" className={classes.message}>
        <VoiceProgress voice={voice} elapsed={elapsed} />
      </p>
    );
  }
  if (message !== null) {
    return (
      <p role="alert" data-part="message" className={classes.alert}>
        <Icon name="alert" className={classes.icon} />
        <span>{message}</span>
      </p>
    );
  }
  if (voiceStatus === "idle") return null;
  return (
    <p role="status" data-part="message" className={classes.message}>
      <VoiceResult status={voiceStatus} detail={voiceDetail} entered={false} />
    </p>
  );
};

export const ReviewEditForm = ({ id, label, body, error = null, saving = false, voice, voiceReason = null, elapsed = 0, levels = [], finishing, voiceStatus = "idle", voiceDetail = null, onBodyChange, onSubmit, onCancel, onVoiceStart, onVoiceCancel, onVoicePause, onVoiceResume, onVoiceDone, onVoiceBlocked }: ReviewEditFormProps) => {
  const [empty, setEmpty] = useState(false);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const doneRef = useRef<HTMLButtonElement>(null);
  const submitRef = useRef<HTMLButtonElement>(null);
  const phase = voice ?? "idle";
  useVoiceFocus({ voice: phase, field: fieldRef, done: doneRef, submit: submitRef, status: voiceStatus });
  const trySave = (): void => {
    if (saving) return;
    if (body.trim() === "") {
      setEmpty(true);
      return;
    }
    onSubmit({ id, body });
  };
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    // Esc は書き換えを捨てる（使用する側の「戻る」へ伝えない）
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onCancel(id);
      return;
    }
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
      event.preventDefault();
      trySave();
    }
  };
  const message = empty ? "コメントを入れてから修正してください。" : error;
  const actions = (
    <>
      <Button variant="subtle" className={classes.button} disabled={saving} onClick={() => { onCancel(id); }}>
        キャンセル
      </Button>
      <PendingButton ref={submitRef} type="submit" className={classes.button} title="修正（Ctrl+Enter）" pending={saving}>
        修正
      </PendingButton>
    </>
  );
  return (
    <form
      noValidate
      data-part="edit"
      className={classes.edit}
      onSubmit={(event) => {
        event.preventDefault();
        trySave();
      }}
    >
      {/* 録音中は入力欄の場所に波形を出す（返信の入力と同じ横並びの行に配置し、入力欄の幅に広げる） */}
      <div className={classes.row}>
        <Textarea
          ref={fieldRef}
          aria-label={`${label}の本文`}
          aria-keyshortcuts="Control+Enter"
          // 詳細の全画面が Esc で閉じず、書き換えのみを捨てるようにする
          data-mantine-stop-propagation="true"
          value={body}
          readOnly={fieldLocked({ saving, voice: phase })}
          // 録音中は波形と入れ替えて隠す（削除しないので中身と選んだ範囲が残る）
          hidden={fieldHidden(phase)}
          classNames={{ root: classes.textarea, input: classes.textareaInput }}
          onKeyDown={handleKeyDown}
          onChange={(event) => {
            setEmpty(false);
            onBodyChange(event.target.value);
          }}
        />
        <VoiceWave voice={phase} levels={levels} />
      </div>
      <EditMessage voice={phase} elapsed={elapsed} message={message} voiceStatus={voiceStatus} voiceDetail={voiceDetail} />
      <div className={classes.messages}>
        {voice === undefined ? (
          actions
        ) : (
          <VoiceButtons doneRef={doneRef} submitKind="edit" finishing={finishing} voice={voice} voiceReason={voiceReason} submit={actions} onStart={onVoiceStart} onCancel={onVoiceCancel} onPause={onVoicePause} onResume={onVoiceResume} onDone={(finish) => onVoiceDone?.(finish)} onBlocked={onVoiceBlocked} />
        )}
      </div>
    </form>
  );
};
