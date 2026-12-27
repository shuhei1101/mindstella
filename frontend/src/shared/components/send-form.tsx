// コメントの入力。詳細パネル・詳細の全画面の下端と、コメントの一覧の新規スレッドの入力に配置する、コメントをレビュー中に溜める入力欄と「レビューに追加」のボタン
import { ActionIcon, Button, VisuallyHidden } from "@mantine/core";
import { useEffect, useId, useRef, useState, type FocusEvent, type ReactNode, type RefObject, type SyntheticEvent, type KeyboardEvent } from "react";

import { Icon } from "@/shared/components/icon";
import { VoiceCancelDialog } from "@/shared/components/voice-cancel-dialog";
import { locationLabel, type Location } from "@/shared/core/records";
import { drawWave, formatElapsed, type VoiceFinish } from "@/shared/core/voice";
import { targetLabel } from "@/shared/core/edits";
import { PendingButton } from "@/shared/components/pending-button";
import fieldStyles from "@/shared/styles/field.module.css";

import classes from "./send-form.module.css";

/** 溜める状態。idle は結果を出さない */
export type SendStatus = "idle" | "saving" | "saved" | "empty" | "failed" | "inserted" | "voice-failed";

/** 音声入力の状態（部品設計の `voice`） */
/** `restored` は読み込み直した後に残っている録音がこの入力欄にある */
export type VoicePhase = "idle" | "disabled" | "recording" | "paused" | "transcribing" | "restored";

/** 音声入力の props（コメントの入力と返信の入力で共通） */
export type VoiceProps = {
  voice?: VoicePhase;
  /** マイクのボタンを押せない理由（`voice` が `disabled` のとき） */
  voiceReason?: string | null;
  /** 録音を始めてからの秒数（`voice` が `recording`・`paused` のとき） */
  elapsed?: number;
  /** 録音中の音量の並び（古い順。0〜1。`voice` が `recording`・`paused` のとき） */
  levels?: readonly number[];
  /** 押した終え方（`voice` が `transcribing` のとき。押したボタンの位置に回るマーカーを出す） */
  finishing?: VoiceFinish | undefined;
  onVoiceStart?: (() => void) | undefined;
  onVoiceCancel?: (() => void) | undefined;
  onVoicePause?: (() => void) | undefined;
  onVoiceResume?: (() => void) | undefined;
  onVoiceBlocked?: (() => void) | undefined;
};

type SendFormProps = VoiceProps & {
  /** コメントを向ける項目の ID。null は項目を指さないコメント */
  target: string | null;
  /** 見出しに出す向け先の名前。省くと、一覧を参照しない名前にする */
  targetName?: string;
  /** 添えた箇所 */
  loc: Location | null;
  /** 入力欄の中身 */
  body: string;
  status: SendStatus;
  /** 溜めた後のレビュー中のコメントの件数 */
  count?: number | null;
  /** サーバーが返却した溜められなかった理由。`failed` で null なら届かなかった */
  detail?: string | null;
  /** 畳んだ状態（`target` が null のときだけ使用する） */
  collapsed?: boolean;
  /** `target` が null のときの入力欄の読み上げの名前 */
  label?: string;
  /** 開いているか（`target` があるときだけ使用する）。偽なら見出しの行だけを出す */
  open?: boolean;
  onSubmit: (input: { target: string | null; loc: Location | null; body: string }) => void;
  onInput: (body: string) => void;
  onClearLoc?: () => void;
  onCopyBody?: (body: string) => void;
  onFocus?: () => void;
  onBlur?: (body: string) => void;
  /** 開閉のボタンを押したとき（押した後の開閉） */
  onToggleOpen?: (open: boolean) => void;
  /** 部品の form（使用する側が溜めた後のフォーカスを `focusAfterAdded` で移すのに使用する） */
  formRef?: RefObject<HTMLFormElement | null>;
  /** 録音を終えたとき（押した終え方） */
  onVoiceDone?: (finish: VoiceFinish) => void;
};

/** 溜めているマーカーと文言を出すまでの待ち（ミリ秒）。すぐ終わる処理では点滅させない */
const SENDING_NOTICE_DELAY_MS = 1000;

/** 結果の行の文字の色（空・失敗は文言を本文の色で読み込ませる。マーカーの色は `ResultMessage` が付ける） */
/** 項目を指さないコメントの入力欄の読み上げの名前 */
const NO_TARGET_LABEL = "項目を指さないコメント";

/** 音声入力の結果（挿入した・失敗した）。音声入力の結果でなければ null */
export const VoiceResult = ({ status, detail }: { status: string; detail: string | null }) => {
  if (status === "inserted") {
    return (
      <>
        <Icon name="check" className={classes.icon} />
        <span>文字起こしの結果を挿入しました。</span>
      </>
    );
  }
  if (status === "voice-failed") {
    return (
      <>
        <Icon name="alert" className={classes.icon2} />
        <span>{detail ?? "文字起こしできませんでした。もう一度お試しください。"}</span>
      </>
    );
  }
  return null;
};

/** 録音中・一時停止中・文字起こし中の結果の行。どれでもなければ null */
export const VoiceProgress = ({ voice, elapsed }: { voice: VoicePhase; elapsed: number }) => {
  if (voice === "recording") {
    // 丸と経過の時間は見た目だけにし、読み上げは「録音中」だけにする
    return (
      <>
        <span aria-hidden="true" className={classes.recordingDot} />
        <VisuallyHidden>録音中</VisuallyHidden>
        <span aria-hidden="true" className={classes.elapsed}>
          {formatElapsed(elapsed)}
        </span>
      </>
    );
  }
  if (voice === "paused") {
    // 一時停止の間は丸を出さず、止まった経過の時間を一時停止のアイコンと並べる
    return (
      <>
        <Icon name="pause" />
        <VisuallyHidden>一時停止中</VisuallyHidden>
        <span aria-hidden="true" className={classes.elapsed}>
          {formatElapsed(elapsed)}
        </span>
      </>
    );
  }
  if (voice === "restored") {
    return (
      <>
        <Icon name="mic" />
        <span>{`残っている録音（${formatElapsed(elapsed)}）があります。文字起こしするか破棄してください。`}</span>
      </>
    );
  }
  if (voice === "transcribing") {
    return (
      <>
        <Icon name="spin" className={classes.icon3} />
        <VisuallyHidden>文字起こししています。</VisuallyHidden>
      </>
    );
  }
  return null;
};

/** キャンバスの画素を CSS の大きさ × devicePixelRatio に合わせ（属性は値が変わるときだけ書き換える）、音量の並びを描く。描く幅・高さは画素の数から求め、CSS の大きさが端数でも棒を画素の境にそろえる */
const paintWave = ({ canvas, levels }: { canvas: HTMLCanvasElement; levels: readonly number[] }): void => {
  const context = canvas.getContext("2d");
  if (context === null) return;
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio;
  const pixelWidth = Math.round(rect.width * scale);
  const pixelHeight = Math.round(rect.height * scale);
  if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
  if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
  drawWave({ context, levels, size: { width: pixelWidth / scale, height: pixelHeight / scale, scale }, color: getComputedStyle(canvas).getPropertyValue("--mantine-color-st-review").trim() });
};

/** 録音中・一時停止中に入力欄の場所へ出す波形。音量 1 つを縦の棒 1 本として 1 つのキャンバスに描き、音量が変わっても要素の追加も style の書き換えもしない。読み上げない。一時停止の間は止めたまま薄くする */
export const VoiceWave = ({ voice, levels }: { voice: VoicePhase; levels: readonly number[] }) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const levelsRef = useRef(levels);
  const shown = voice === "recording" || voice === "paused";
  // 音量が変わるたびにキャンバスへ描き直す
  useEffect(() => {
    levelsRef.current = levels;
    if (canvasRef.current !== null) paintWave({ canvas: canvasRef.current, levels });
  }, [levels, shown]);
  // キャンバスの大きさが変わったら描き直す（ブラウザの ResizeObserver と同期する）
  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) return undefined;
    const observer = new ResizeObserver(() => {
      paintWave({ canvas, levels: levelsRef.current });
    });
    observer.observe(canvas);
    return () => {
      observer.disconnect();
    };
  }, [shown]);
  return shown ? (
    <div data-part="voice-wave" data-paused={voice === "paused" || undefined} className={classes.wave} aria-hidden="true">
      <canvas ref={canvasRef} className={classes.canvas} />
    </div>
  ) : null;
};

/** 入力欄を書き換えられないか（溜めている間・録音中・文字起こし中） */
export const fieldLocked = ({ saving, voice }: { saving: boolean; voice: VoicePhase }): boolean => saving || voice === "recording" || voice === "paused" || voice === "transcribing";

/** 結果の行に音声入力の途中の表示（経過の時間・文字起こし中・残っている録音の案内）を出すか。残っている録音の案内は、失敗の理由（`failed`）がある間は出さない */
export const voiceProgressShown = ({ voice, failed }: { voice: VoicePhase; failed: boolean }): boolean => voice === "recording" || voice === "paused" || voice === "transcribing" || (voice === "restored" && !failed);

/** 入力欄を波形と入れ替えて隠すか（録音中・一時停止中） */
export const fieldHidden = (voice: VoicePhase): boolean => voice === "recording" || voice === "paused";

/** 録音・文字起こしを終えた時点のフォーカスの扱い。`field` は入力欄へ移す、`wait` は結果を待つ、`none` は移さない。終えた時点でなければ null */
const voiceEndFocus = ({ before, voice, finish, status }: { before: VoicePhase; voice: VoicePhase; finish: VoiceFinish | undefined; status: string }): "field" | "wait" | "none" | null => {
  if (voice === "idle" && (before === "recording" || (before === "transcribing" && finish !== "submit"))) return "field";
  if (before !== "transcribing") return null;
  if (status === "voice-failed") return "field";
  // 結果より先に押せなくなるのは、向けた先が録音していない入力欄へ変わったとき
  return voice === "disabled" ? "none" : "wait";
};

/** 録音を始めたとき・録音中の入力欄が付いたときは「挿入」へ（一時停止からの再開を除く）、終えたら入力欄の録音前の範囲へフォーカスを移す（入力欄は隠すだけで削除しないため、選んだ範囲が残る）。右端のボタンで終えたときは、失敗したときだけ入力欄へ移す（溜めた・修正した後の移動先は使用する側が決める） */
export const useVoiceFocus = ({ voice, field, done, finishing, status }: { voice: VoicePhase; field: RefObject<HTMLTextAreaElement | null>; done: RefObject<HTMLButtonElement | null>; finishing: VoiceFinish | undefined; status: string }): void => {
  const previous = useRef<VoicePhase>("idle");
  // 文字起こし中に押されていた終え方（`finishing` は文字起こしを終えると無くなる）
  const pressed = useRef<VoiceFinish | undefined>(undefined);
  // 文字起こしを終えてから結果が届くまでの、終えたときの `status`（待っていなければ null）
  const waiting = useRef<string | null>(null);
  useEffect(() => {
    const before = previous.current;
    previous.current = voice;
    // 一時停止からの再開では、押した位置のボタンにフォーカスを残す
    if (voice === "recording" && before !== "recording" && before !== "paused") done.current?.focus();
    if (voice === "transcribing") pressed.current = finishing;
    if (voice === "recording" || voice === "paused" || voice === "transcribing") {
      waiting.current = null;
      return;
    }
    const ending = voiceEndFocus({ before, voice, finish: pressed.current, status });
    if (ending !== null) {
      waiting.current = ending === "wait" ? status : null;
      if (ending === "field") field.current?.focus();
      return;
    }
    if (waiting.current === null || waiting.current === status) return;
    waiting.current = null;
    if (status === "voice-failed") field.current?.focus();
  }, [voice, field, done, finishing, status]);
};

/** 溜めた後に、表示の設定に従って入力の入力欄か「レビューに追加」へフォーカスを移す（`form` は溜めた入力の form） */
export const focusAfterAdded = ({ form, target }: { form: HTMLFormElement | null; target: "input" | "submit" }): void => {
  form?.querySelector<HTMLElement>(target === "submit" ? 'button[type="submit"]' : "textarea")?.focus();
};

type ActiveVoice = Extract<VoicePhase, "recording" | "paused" | "transcribing" | "restored">;

/** 録音を取り消す（一時停止の間）・残っている録音を破棄する（restored）ボタン */
const DiscardButton = ({ restored, onClick }: { restored: boolean; onClick: () => void }) => {
  const label = restored ? "残っている録音を破棄" : "録音を取り消す";
  return (
    <ActionIcon key="cancel" type="button" variant="default" className={classes.voiceButton} aria-label={label} data-tooltip={label} onClick={onClick}>
      <Icon name="trash" />
    </ActionIcon>
  );
};

/** 右端のボタンの操作。`send` はコメント・返信のレビュー中への追加、`edit` はレビュー中の書き込みの修正 */
type VoiceSubmitKind = "send" | "edit";

type FinishButtonsProps = { submitKind: VoiceSubmitKind; finishing: VoiceFinish | null; doneRef?: RefObject<HTMLButtonElement | null> | undefined; onDone: (finish: VoiceFinish) => void };

/** 録音を終えるボタンの見た目。文字起こし中に押したボタンだけ、回るマーカーと「文字起こし中」に替える */
const finishLook = ({ pressed, label, tip, icon, focus }: { pressed: boolean; label: string; tip: string; icon: "check" | "comment"; focus?: string | undefined }) =>
  pressed ? { label: "文字起こし中", tip: "文字起こし中", icon: "spin" as const, iconClass: classes.spin, focus: "voice-busy" } : { label, tip, icon, iconClass: undefined, focus };

/** 録音を終える 2 つのボタン（左が入力欄への挿入、右端がレビュー中への追加か修正）。文字起こし中はどちらも押せなくし、押したボタンの位置に回るマーカーを出す */
const FinishButtons = ({ submitKind, finishing, doneRef, onDone }: FinishButtonsProps) => {
  const busy = finishing !== null;
  const submitting = finishing === "submit";
  const insert = finishLook({ pressed: finishing === "insert", label: "挿入", tip: "文字起こしして挿入", icon: "check", focus: busy ? undefined : "voice-insert" });
  const submit = finishLook({ pressed: submitting, label: "レビューに追加", tip: submitKind === "send" ? "文字起こししてレビューに追加" : "文字起こしして修正", icon: "comment" });
  return (
    <>
      <ActionIcon key="insert" type="button" variant="default" className={classes.voiceButton} ref={doneRef} aria-label={insert.label} data-tooltip={insert.tip} data-focus={insert.focus} aria-busy={finishing === "insert"} disabled={busy} onClick={() => { onDone("insert"); }}>
        <Icon name={insert.icon} className={insert.iconClass} />
      </ActionIcon>
      {submitKind === "send" ? (
        <ActionIcon key="submit" type="button" className={classes.voiceButton} aria-label={submit.label} data-tooltip={submit.tip} data-focus={submit.focus} aria-busy={submitting} disabled={busy} onClick={() => { onDone("submit"); }}>
          <Icon name={submit.icon} className={submit.iconClass} />
        </ActionIcon>
      ) : (
        <Button key="submit" type="button" className={classes.voiceSubmitText} data-tooltip={submit.tip} data-focus={submit.focus} aria-busy={submitting} disabled={busy} loading={submitting} onClick={() => { onDone("submit"); }}>
          修正
        </Button>
      )}
    </>
  );
};

/** 録音中・一時停止中・文字起こし中・残っている録音のボタン（recording・transcribing は一時停止と終え方の 2 つ、paused は録音を取り消す・再開と終え方の 2 つ、restored は破棄と終え方の 2 つ）。録音を取り消すときは確認のモーダルを出す。一時停止の位置のボタンは同じ要素のまま中身だけを替え、押した位置にフォーカスを残す */
const ActiveVoiceButtons = ({ voice, submitKind, finishing, doneRef, onCancel, onPause, onResume, onDone }: { voice: ActiveVoice; submitKind: VoiceSubmitKind; finishing: VoiceFinish; doneRef?: RefObject<HTMLButtonElement | null> | undefined; onCancel?: (() => void) | undefined; onPause?: (() => void) | undefined; onResume?: (() => void) | undefined; onDone: (finish: VoiceFinish) => void }) => {
  const [confirming, setConfirming] = useState(false);
  const mainRef = useRef<HTMLButtonElement>(null);
  const busy = voice === "transcribing";
  const paused = voice === "paused";
  const restored = voice === "restored";
  const resume = (): void => {
    // 「録音を取り消す」は再開すると消えるため、押す前に一時停止の位置へフォーカスを移しておく
    mainRef.current?.focus();
    onResume?.();
  };
  return (
    <div className={classes.voiceButtons}>
      {paused || restored ? <DiscardButton restored={restored} onClick={() => { setConfirming(true); }} /> : null}
      {restored ? null : (
        <ActionIcon key="main" ref={mainRef} type="button" variant="default" className={classes.voiceButton} aria-label={paused ? "再開" : "一時停止"} data-tooltip={paused ? "録音を再開" : "録音を一時停止"} disabled={busy} onClick={paused ? resume : onPause}>
          <Icon name={paused ? "mic" : "pause"} />
        </ActionIcon>
      )}
      <FinishButtons submitKind={submitKind} finishing={busy ? finishing : null} doneRef={doneRef} onDone={onDone} />
      <VoiceCancelDialog
        variant={restored ? "discard" : "cancel"}
        open={confirming}
        onOpenChange={setConfirming}
        onConfirm={() => {
          setConfirming(false);
          onCancel?.();
        }}
      />
    </div>
  );
};

/** 入力欄の右に並べる音声入力のボタン（idle・disabled はマイクと submit、それ以外は録音中のボタン） */
export const VoiceButtons = ({ voice, voiceReason, submit, doneRef, submitKind = "send", finishing = "submit", onStart, onCancel, onPause, onResume, onDone, onBlocked }: { voice: VoicePhase; voiceReason: string | null; submit: ReactNode; doneRef?: RefObject<HTMLButtonElement | null>; submitKind?: VoiceSubmitKind; finishing?: VoiceFinish | undefined; onStart?: (() => void) | undefined; onCancel?: (() => void) | undefined; onPause?: (() => void) | undefined; onResume?: (() => void) | undefined; onDone: (finish: VoiceFinish) => void; onBlocked?: (() => void) | undefined }) => {
  const tipId = useId();
  if (voice === "recording" || voice === "paused" || voice === "transcribing" || voice === "restored") {
    return <ActiveVoiceButtons voice={voice} submitKind={submitKind} finishing={finishing} doneRef={doneRef} onCancel={onCancel} onPause={onPause} onResume={onResume} onDone={onDone} />;
  }
  const blocked = voice === "disabled";
  return (
    <>
      <ActionIcon type="button" variant="default" className={classes.voiceButton} aria-label="音声で入力" data-tooltip={blocked ? (voiceReason ?? undefined) : "音声で入力"} aria-disabled={blocked ? true : undefined} aria-describedby={blocked ? tipId : undefined} onClick={blocked ? onBlocked : onStart}>
        <Icon name="mic" />
      </ActionIcon>
      {blocked ? (
        <span id={tipId} className={classes.srOnly}>
          {voiceReason}
        </span>
      ) : null}
      {submit}
    </>
  );
};

/** 結果のマーカーと文言 */
const ResultMessage = ({ status, count, detail, showSpinner, onCopy }: { status: SendStatus; count: number | null; detail: string | null; showSpinner: boolean; onCopy: () => void }) => {
  if (status === "saving") {
    // 回るマーカーは「レビューに追加」に重ねるので、結果の行は文言だけ
    return showSpinner ? <span>レビューに追加しています</span> : null;
  }
  if (status === "saved") {
    return (
      <>
        <Icon name="check" className={classes.icon} />
        <span>{`レビューに追加しました（レビュー中 ${String(count ?? 0)} 件）。`}</span>
      </>
    );
  }
  if (status === "empty") {
    return (
      <>
        <Icon name="alert" className={classes.icon2} />
        <span>コメントを入れてから追加してください。</span>
      </>
    );
  }
  if (status === "failed") {
    if (detail !== null) {
      return (
        <>
          <Icon name="alert" className={classes.icon2} />
          <span>{`レビューに追加できませんでした。${detail}`}</span>
        </>
      );
    }
    return (
      <>
        <Icon name="alert" className={classes.icon2} />
        <span className={classes.failure}>
          <span>レビューに追加できませんでした。サーバーが止まっています。起動スクリプトで再起動し、画面を再読み込みしてから追加してください。</span>
          <ActionIcon variant="subtle" className={classes.copy} aria-label="本文をコピー" data-tooltip="本文をコピー" onClick={onCopy}>
            <Icon name="copy" />
          </ActionIcon>
        </span>
      </>
    );
  }
  return null;
};

/** 結果の行の中身（録音中・文字起こし中、失敗の理由、残っている録音の案内、音声入力の結果、溜めた結果の順に選ぶ） */
const FormMessage = ({ voice, elapsed, status, count, detail, showSpinner, onCopy }: { voice: VoicePhase; elapsed: number; status: SendStatus; count: number | null; detail: string | null; showSpinner: boolean; onCopy: () => void }) => {
  if (voiceProgressShown({ voice, failed: status === "failed" || status === "empty" || status === "voice-failed" })) return <VoiceProgress voice={voice} elapsed={elapsed} />;
  if (status === "inserted" || status === "voice-failed") return <VoiceResult status={status} detail={detail} />;
  return <ResultMessage status={status} count={count} detail={detail} showSpinner={showSpinner} onCopy={onCopy} />;
};

/** 入力欄の `aria-describedby`（畳んだ状態は結果を出さないので指さない。添えた箇所があれば箇所も指す） */
const describedByOf = ({ folded, locId, messageId }: { folded: boolean; locId: string | null; messageId: string }): string | undefined => {
  if (folded) return undefined;
  return locId === null ? messageId : `${locId} ${messageId}`;
};

/** 見出しの行（「{ID} へのコメント」・下書きのマーカー・開閉のボタン） */
const FormHead = ({ targetName, fieldId, bodyId, open, hasDraft, onToggleOpen }: { targetName: string; fieldId: string; bodyId: string; open: boolean; hasDraft: boolean; onToggleOpen?: ((open: boolean) => void) | undefined }) => {
  const toggleLabel = open ? "コメントの入力を閉じる" : "コメントの入力を開く";
  const name = (
    <>
      <span className={classes.targetId}>{targetName}</span> へのコメント
    </>
  );
  return (
    <div className={classes.head}>
      {open ? (
        <label htmlFor={fieldId} className={classes.headLabel}>
          {name}
        </label>
      ) : (
        <span className={classes.headLabel}>{name}</span>
      )}
      {!open && hasDraft ? (
        <span className={classes.draft}>
          <Icon name="edit" />
          下書き
        </span>
      ) : null}
      <ActionIcon variant="subtle" className={classes.toggle} aria-expanded={open} aria-controls={bodyId} aria-label={toggleLabel} data-tooltip={toggleLabel} onClick={() => onToggleOpen?.(!open)}>
        <Icon name="chev" className={open ? classes.chevronOpen : classes.chevron} />
      </ActionIcon>
    </div>
  );
};

/** 添えた箇所（名前・選んだ文・解除する ×） */
const LocationChip = ({ loc, id, onClearLoc }: { loc: Location; id: string; onClearLoc?: (() => void) | undefined }) => (
  <div id={id} className={classes.location}>
    <div className={classes.locationHead}>
      <span className={classes.locationName}>{locationLabel(loc)}</span>
      <ActionIcon variant="subtle" aria-label="箇所を解除" data-tooltip="箇所を解除" onClick={onClearLoc}>
        <Icon name="x" />
      </ActionIcon>
    </div>
    <blockquote className={classes.blockquote}>{loc.quote}</blockquote>
  </div>
);

export const SendForm = ({ target, targetName, loc, body, status, count = null, detail = null, collapsed = false, label = NO_TARGET_LABEL, open = true, voice = "idle", voiceReason = null, elapsed = 0, levels = [], finishing, onSubmit, onInput, onClearLoc, onCopyBody, onFocus, onBlur, onToggleOpen, onVoiceStart, onVoiceCancel, onVoicePause, onVoiceResume, onVoiceDone, onVoiceBlocked, formRef }: SendFormProps) => {
  const fieldId = useId();
  const messageId = `${fieldId}-msg`;
  const locId = `${fieldId}-loc`;
  const bodyId = `${fieldId}-body`;
  const folded = collapsed && target === null;
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const doneRef = useRef<HTMLButtonElement>(null);
  useVoiceFocus({ voice, field: fieldRef, done: doneRef, finishing, status });
  // 空白だけで溜めようとしたか（次に書き換えるまで出す）
  const [empty, setEmpty] = useState(false);
  // 溜めているマーカーは待ちの後に出す
  const [showSpinner, setShowSpinner] = useState(false);
  useEffect(() => {
    if (status !== "saving") return undefined;
    const timer = window.setTimeout(() => {
      setShowSpinner(true);
    }, SENDING_NOTICE_DELAY_MS);
    return () => {
      window.clearTimeout(timer);
      setShowSpinner(false);
    };
  }, [status]);
  const shown: SendStatus = empty ? "empty" : status;

  const trySave = (): void => {
    if (status === "saving") return;
    if (body.trim() === "") {
      // 溜めず、入力欄へフォーカスを戻す
      setEmpty(true);
      fieldRef.current?.focus();
      return;
    }
    onSubmit({ target, loc, body });
  };
  const handleSubmit = (event: SyntheticEvent<HTMLFormElement>): void => {
    event.preventDefault();
    trySave();
  };
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    // 変換の確定の Enter では溜めない
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
      event.preventDefault();
      trySave();
    }
  };
  const handleBlur = (event: FocusEvent<HTMLFormElement>): void => {
    // フォーカスが部品の外へ出たときだけ通知する
    const next = event.relatedTarget as Node | null;
    if (next === null || !event.currentTarget.contains(next)) onBlur?.(body);
  };

  // 入力欄と、その右の「レビューに追加」（アイコンだけのボタン）の行。結果は行の下に幅いっぱいで出す
  const field = (
    <textarea
      ref={fieldRef}
      id={fieldId}
      name="body"
      rows={1}
      value={body}
      // 畳んだ状態は 1 行のまま伸ばさない
      data-folded={folded || undefined}
      className={`${fieldStyles.field} ${classes.field}`}
      aria-label={target === null ? label : undefined}
      aria-describedby={describedByOf({ folded, locId: target !== null && loc !== null ? locId : null, messageId })}
      aria-keyshortcuts="Control+Enter"
      aria-invalid={shown === "empty" ? true : undefined}
      readOnly={fieldLocked({ saving: status === "saving", voice })}
      // 録音中は波形と入れ替えて隠す（削除しないので中身と選んだ範囲が残る）
      hidden={fieldHidden(voice)}
      onChange={(event) => {
        setEmpty(false);
        onInput(event.target.value);
      }}
      onFocus={onFocus}
      onKeyDown={handleKeyDown}
    />
  );
  const line = folded ? (
    field
  ) : (
    <div className={classes.row}>
      {field}
      <VoiceWave voice={voice} levels={levels} />
      <VoiceButtons
        doneRef={doneRef}
        voice={voice}
        voiceReason={voiceReason}
        onStart={onVoiceStart}
        onCancel={onVoiceCancel}
        onPause={onVoicePause}
        onResume={onVoiceResume}
        onBlocked={onVoiceBlocked}
        finishing={finishing}
        onDone={(finish) => onVoiceDone?.(finish)}
        submit={
          <PendingButton type="submit" className={classes.submit} aria-label="レビューに追加" data-tooltip="レビューに追加（Ctrl+Enter）" aria-keyshortcuts="Control+Enter" pending={status === "saving"}>
            <Icon name="comment" />
          </PendingButton>
        }
      />
    </div>
  );
  const message = folded ? null : (
    <p id={messageId} role="status" data-status={shown} className={classes.message}>
      <FormMessage voice={voice} elapsed={elapsed} status={shown} count={count} detail={detail} showSpinner={showSpinner} onCopy={() => onCopyBody?.(body)} />
    </p>
  );

  return (
    <form ref={formRef} noValidate data-id={target ?? undefined} data-collapsed={folded ? "" : undefined} data-closed={(!open && target !== null) || undefined} className={classes.form} onSubmit={handleSubmit} onBlur={handleBlur}>
      {target === null ? (
        <>
          {line}
          {message}
        </>
      ) : (
        <>
          <FormHead targetName={targetName ?? targetLabel(target)} fieldId={fieldId} bodyId={bodyId} open={open} hasDraft={body.trim() !== ""} onToggleOpen={onToggleOpen} />
          <div id={bodyId} hidden={!open} className={classes.body}>
            {loc !== null ? <LocationChip loc={loc} id={locId} onClearLoc={onClearLoc} /> : null}
            {line}
            {message}
          </div>
        </>
      )}
    </form>
  );
};
