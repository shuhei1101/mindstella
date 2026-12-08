// コメントの入力。詳細パネル・詳細の全画面の下端と、コメントの一覧の新規スレッドの入力に配置する、コメントをレビュー中に溜める入力欄と「レビューに追加」のボタン
import { useEffect, useId, useRef, useState, type FocusEvent, type ReactNode, type RefObject, type SyntheticEvent, type KeyboardEvent } from "react";

import { Icon } from "@/shared/components/icon";
import { VoiceCancelDialog } from "@/shared/components/voice-cancel-dialog";
import { Button } from "@/shared/components/ui/button";
import { Textarea } from "@/shared/components/ui/textarea";
import { locationLabel, type Location } from "@/shared/core/records";
import { drawWave, formatElapsed } from "@/shared/core/voice";
import { cn } from "@/shared/lib/cn";
import { useFocusAfterAddTarget } from "@/shared/stores/prefs-store";
import { targetLabel } from "@/shared/core/edits";

/** 溜める状態。idle は結果を出さない */
export type SendStatus = "idle" | "saving" | "saved" | "empty" | "failed" | "sent" | "inserted" | "reviewed" | "voice-failed";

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
  /** `status` が `sent` のとき、Claude Code へ入力したか */
  entered?: boolean;
  onVoiceStart?: () => void;
  onVoiceCancel?: () => void;
  onVoicePause?: () => void;
  onVoiceResume?: () => void;
  onVoiceBlocked?: () => void;
};

export type SendFormProps = VoiceProps & {
  /** コメントを向ける項目の ID。null は項目を指さないコメント */
  target: string | null;
  /** 添えた箇所 */
  loc: Location | null;
  /** 入力欄の中身 */
  body: string;
  status: SendStatus;
  /** 溜めた後のレビュー中のコメントの件数 */
  count?: number | null;
  /** サーバーが返却した溜められなかった理由。`failed` で null なら届かなかった */
  detail?: string | null;
  /** 畳んだ構造（`target` が null のときだけ使用する） */
  collapsed?: boolean;
  /** `target` が null のときの入力欄の読み上げの名前 */
  label?: string;
  /** 開いているか（`target` があるときだけ使用する）。偽なら見出しの行だけを出す */
  open?: boolean;
  onSubmit: (target: string | null, loc: Location | null, body: string) => void;
  onInput: (body: string) => void;
  onClearLoc?: () => void;
  onCopyBody?: (body: string) => void;
  onFocus?: () => void;
  onBlur?: (body: string) => void;
  /** 開閉のボタンを押したとき（押した後の開閉） */
  onToggleOpen?: (open: boolean) => void;
  /** 部品の form（使用する側が溜めた後のフォーカスを `focusAfterAdded` で移すのに使用する） */
  formRef?: RefObject<HTMLFormElement | null>;
  /** 録音中の ✓（入力欄の中身そのまま） */
  onVoiceDone?: (target: string | null, loc: Location | null, body: string) => void;
};

/** 溜めているマーカーと文言を出すまでの待ち（ミリ秒）。すぐ終わる処理では点滅させない */
const SENDING_NOTICE_DELAY_MS = 1000;

/** 結果の行の文字の色（空・失敗は文言を本文の色で読み込ませる。マーカーの色は `ResultMessage` が付ける） */
const RESULT_TONE = { idle: "", saving: "", saved: "", empty: "text-foreground", failed: "text-foreground", sent: "", inserted: "", reviewed: "", "voice-failed": "text-foreground" } as const satisfies Record<SendStatus, string>;

/** 項目を指さないコメントの入力欄の読み上げの名前 */
const NO_TARGET_LABEL = "項目を指さないコメント";

/** 音声入力の結果（送信した・挿入した・レビュー中に追加した・失敗した）。音声入力の結果でなければ null */
export const VoiceResult = ({ status, detail, entered }: { status: string; detail: string | null; entered: boolean }) => {
  if (status === "sent") {
    return (
      <>
        <Icon name="check" className="text-mark" />
        <span>{entered ? "送信し、Claude Code へ入力しました。" : "送信しました。Claude Code へは入力していません。"}</span>
      </>
    );
  }
  if (status === "inserted") {
    return (
      <>
        <Icon name="check" className="text-mark" />
        <span>文字起こしの結果を挿入しました。</span>
      </>
    );
  }
  if (status === "reviewed") {
    return (
      <>
        <Icon name="check" className="text-mark" />
        <span>文字起こしの結果をレビュー中に追加しました。</span>
      </>
    );
  }
  if (status === "voice-failed") {
    return (
      <>
        <Icon name="alert" className="text-st-review" />
        <span>{detail ?? "文字起こしできませんでした。もう一度お試しください。"}</span>
      </>
    );
  }
  return null;
};

/** 録音中・一時停止中・文字起こし中の結果の行。どれでもなければ null */
export const VoiceProgress = ({ voice, elapsed }: { voice: VoicePhase; elapsed: number }) => {
  if (voice === "recording") {
    // 丸と経過の時間は確認した目だけにし、読み上げは「録音中」だけにする
    return (
      <>
        <span aria-hidden="true" className="mt-1 size-2.5 shrink-0 rounded-full bg-st-review" />
        <span className="sr-only">録音中</span>
        <span aria-hidden="true" className="font-mono text-foreground tabular-nums">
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
        <span className="sr-only">一時停止中</span>
        <span aria-hidden="true" className="font-mono text-foreground tabular-nums">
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
        <Icon name="spin" className="animate-spin" />
        <span className="sr-only">文字起こししています。</span>
      </>
    );
  }
  return null;
};

/** キャンバスの画素を CSS の大きさ × devicePixelRatio に合わせ（属性は値が変わるときだけ書き換える）、音量の並びを描く。描く幅・高さは画素の数から求め、CSS の大きさが端数でも棒を画素の境にそろえる */
const paintWave = (canvas: HTMLCanvasElement, levels: readonly number[]): void => {
  const context = canvas.getContext("2d");
  if (context === null) return;
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio;
  const pixelWidth = Math.round(rect.width * scale);
  const pixelHeight = Math.round(rect.height * scale);
  if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
  if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
  drawWave(context, levels, { width: pixelWidth / scale, height: pixelHeight / scale, scale }, getComputedStyle(canvas).getPropertyValue("--st-review").trim());
};

/** 録音中・一時停止中に入力欄の場所へ出す波形。音量 1 つを縦の棒 1 本として 1 つのキャンバスに描き、音量が変わっても要素の追加も style の書き換えもしない。読み上げない。一時停止の間は止めたまま薄くする */
export const VoiceWave = ({ voice, levels }: { voice: VoicePhase; levels: readonly number[] }) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const levelsRef = useRef(levels);
  const shown = voice === "recording" || voice === "paused";
  // 音量が変わるたびにキャンバスへ描き直す
  useEffect(() => {
    levelsRef.current = levels;
    if (canvasRef.current !== null) paintWave(canvasRef.current, levels);
  }, [levels, shown]);
  // キャンバスの大きさが変わったら描き直す（ブラウザの ResizeObserver と同期する）
  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) return undefined;
    const observer = new ResizeObserver(() => {
      paintWave(canvas, levelsRef.current);
    });
    observer.observe(canvas);
    return () => {
      observer.disconnect();
    };
  }, [shown]);
  return shown ? (
    <div data-part="voice-wave" data-paused={voice === "paused" || undefined} className={cn("wave-send text-small", voice === "paused" && "opacity-50")} aria-hidden="true">
      <canvas ref={canvasRef} className="wave-canvas" />
    </div>
  ) : null;
};

/** 入力欄を書き換えられないか（溜めている間・録音中・文字起こし中） */
export const fieldLocked = (saving: boolean, voice: VoicePhase): boolean => saving || voice === "recording" || voice === "paused" || voice === "transcribing";

/** 入力欄を波形と入れ替えて隠すか（録音中・一時停止中） */
export const fieldHidden = (voice: VoicePhase): boolean => voice === "recording" || voice === "paused";

/** 録音を始めたとき・録音中の入力欄が付いたときは ✓ へ（一時停止からの再開を除く）、終えたら入力欄の録音前の範囲へフォーカスを移す（入力欄は隠すだけで除外しないため、選んだ範囲が残る）。溜めた・送信した（`reviewed`・`sent`）後は、入力欄へ戻さない設定なら ✓ の位置に戻った「レビューに追加」へ移す */
export const useVoiceFocus = (voice: VoicePhase, field: RefObject<HTMLTextAreaElement | null>, done: RefObject<HTMLButtonElement | null>, submit: RefObject<HTMLButtonElement | null>, status: string): void => {
  const previous = useRef<VoicePhase>("idle");
  const target = useFocusAfterAddTarget();
  useEffect(() => {
    const before = previous.current;
    previous.current = voice;
    // 一時停止からの再開では、押した位置のボタンにフォーカスを残す
    if (voice === "recording" && before !== "recording" && before !== "paused") done.current?.focus();
    if (voice !== "idle" || (before !== "recording" && before !== "transcribing")) return;
    if ((status === "reviewed" || status === "sent") && target === "submit") submit.current?.focus();
    else field.current?.focus();
  }, [voice, field, done, submit, status, target]);
};

/** 溜めた後に、表示の設定に従って入力の入力欄か「レビューに追加」へフォーカスを移す（`form` は溜めた入力の form） */
export const focusAfterAdded = (form: HTMLFormElement | null, target: "input" | "submit"): void => {
  form?.querySelector<HTMLElement>(target === "submit" ? 'button[type="submit"]' : "textarea")?.focus();
};

/** 音声入力のボタンの大きさ。`send` はコメント・返信の入力（1 行の入力欄と同じ高さ）、`compact` は修正の入力（並ぶ「キャンセル」「修正」と同じ高さ。タッチの端末ではどちらも 44px） */
export type VoiceButtonSize = "send" | "compact";

const VOICE_BUTTON_SIZE = {
  send: "size-send pointer-coarse:size-11",
  compact: "size-8 pointer-coarse:size-11",
} as const satisfies Record<VoiceButtonSize, string>;

/** 押せない間の見た目（面を沈める） */
const DISABLED_LOOK = "disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100";

type ActiveVoice = Extract<VoicePhase, "recording" | "paused" | "transcribing" | "restored">;

/** 録音を取り消す（一時停止の間）・残っている録音を破棄する（restored）ボタン */
const DiscardButton = ({ restored, sizeClass, onClick }: { restored: boolean; sizeClass: string; onClick: () => void }) => {
  const label = restored ? "残っている録音を破棄" : "録音を取り消す";
  return (
    <Button key="cancel" type="button" variant="outline" size="icon" className={sizeClass} aria-label={label} title={label} onClick={onClick}>
      <Icon name="trash" />
    </Button>
  );
};

/** 録音中・一時停止中・文字起こし中・残っている録音のボタン（recording・transcribing は一時停止と ✓、paused は録音を取り消す・再開・✓）。録音を取り消すときは確認のモーダルを出す。一時停止の位置のボタンは同じ要素のまま中身だけを替え、押した位置にフォーカスを残す */
const ActiveVoiceButtons = ({ voice, sizeClass, doneRef, onCancel, onPause, onResume, onDone }: { voice: ActiveVoice; sizeClass: string; doneRef?: RefObject<HTMLButtonElement | null>; onCancel?: () => void; onPause?: () => void; onResume?: () => void; onDone: () => void }) => {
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
    <div className="flex shrink-0 items-end gap-2">
      {paused || restored ? <DiscardButton restored={restored} sizeClass={sizeClass} onClick={() => setConfirming(true)} /> : null}
      {restored ? null : (
        <Button key="main" ref={mainRef} type="button" variant="outline" size="icon" className={cn(sizeClass, DISABLED_LOOK)} aria-label={paused ? "再開" : "一時停止"} title={paused ? "録音を再開" : "録音を一時停止"} disabled={busy} onClick={paused ? resume : onPause}>
          <Icon name={paused ? "mic" : "pause"} />
        </Button>
      )}
      <Button key="done" type="button" size="icon" className={cn(sizeClass, DISABLED_LOOK, "aria-busy:disabled:cursor-progress")} ref={doneRef} aria-label={busy ? "文字起こし中" : "文字起こし"} title={busy ? "文字起こし中" : "文字起こし"} aria-busy={busy} disabled={busy} onClick={onDone}>
        <Icon name={busy ? "spin" : "check"} className={busy ? "animate-spin" : undefined} />
      </Button>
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
export const VoiceButtons = ({ voice, voiceReason, submit, doneRef, size = "send", onStart, onCancel, onPause, onResume, onDone, onBlocked }: { voice: VoicePhase; voiceReason: string | null; submit: ReactNode; doneRef?: RefObject<HTMLButtonElement | null>; size?: VoiceButtonSize; onStart?: () => void; onCancel?: () => void; onPause?: () => void; onResume?: () => void; onDone: () => void; onBlocked?: () => void }) => {
  const tipId = useId();
  const sizeClass = VOICE_BUTTON_SIZE[size];
  if (voice === "recording" || voice === "paused" || voice === "transcribing" || voice === "restored") {
    return <ActiveVoiceButtons voice={voice} sizeClass={sizeClass} doneRef={doneRef} onCancel={onCancel} onPause={onPause} onResume={onResume} onDone={onDone} />;
  }
  const blocked = voice === "disabled";
  return (
    <>
      <Button type="button" variant="outline" size="icon" className={cn("shrink-0", sizeClass, blocked && "cursor-not-allowed bg-muted text-muted-foreground")} aria-label="音声で入力" title={blocked ? (voiceReason ?? undefined) : "音声で入力"} aria-disabled={blocked ? true : undefined} aria-describedby={blocked ? tipId : undefined} onClick={blocked ? onBlocked : onStart}>
        <Icon name="mic" />
      </Button>
      {blocked ? (
        <span id={tipId} className="sr-only">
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
        <Icon name="check" className="text-mark" />
        <span>{`レビューに追加しました（レビュー中 ${String(count ?? 0)} 件）。`}</span>
      </>
    );
  }
  if (status === "empty") {
    return (
      <>
        <Icon name="alert" className="text-st-review" />
        <span>コメントを入れてから追加してください。</span>
      </>
    );
  }
  if (status === "failed") {
    if (detail !== null) {
      return (
        <>
          <Icon name="alert" className="text-st-review" />
          <span>{`レビューに追加できませんでした。${detail}`}</span>
        </>
      );
    }
    return (
      <>
        <Icon name="alert" className="text-st-review" />
        <span className="grid gap-1">
          <span>レビューに追加できませんでした。サーバーが止まっています。起動スクリプトで再起動し、示された新しい URL で開いてから追加してください。</span>
          <Button variant="ghost" size="icon" className="-ml-1 size-6 justify-self-start" aria-label="本文をコピー" title="本文をコピー" onClick={onCopy}>
            <Icon name="copy" />
          </Button>
        </span>
      </>
    );
  }
  return null;
};

/** 結果の行の中身（録音中・文字起こし中、音声入力の結果、溜めた結果の順に選ぶ） */
const FormMessage = ({ voice, elapsed, status, count, detail, entered, showSpinner, onCopy }: { voice: VoicePhase; elapsed: number; status: SendStatus; count: number | null; detail: string | null; entered: boolean; showSpinner: boolean; onCopy: () => void }) => {
  if (voice === "recording" || voice === "paused" || voice === "transcribing" || voice === "restored") return <VoiceProgress voice={voice} elapsed={elapsed} />;
  if (status === "sent" || status === "inserted" || status === "reviewed" || status === "voice-failed") return <VoiceResult status={status} detail={detail} entered={entered} />;
  return <ResultMessage status={status} count={count} detail={detail} showSpinner={showSpinner} onCopy={onCopy} />;
};

/** 入力欄の構造ごとのクラス（畳んだ構造は 1 行のまま伸ばさない） */
const FIELD_CLASS = {
  folded: "field-sizing-fixed h-8 resize-none overflow-hidden py-1",
  open: "field-sizing-content min-w-0 flex-1 resize-y field-send pointer-coarse:min-h-11",
} as const;

/** 入力欄の `aria-describedby`（畳んだ構造は結果を出さないので指さない。添えた箇所があれば箇所も指す） */
const describedByOf = (folded: boolean, locId: string | null, messageId: string): string | undefined => {
  if (folded) return undefined;
  return locId === null ? messageId : `${locId} ${messageId}`;
};

/** 見出しの行（「{ID} へのコメント」・下書きのマーカー・開閉のボタン） */
const FormHead = ({ target, fieldId, bodyId, open, hasDraft, onToggleOpen }: { target: string; fieldId: string; bodyId: string; open: boolean; hasDraft: boolean; onToggleOpen?: (open: boolean) => void }) => {
  const toggleLabel = open ? "コメントの入力を閉じる" : "コメントの入力を開く";
  const name = (
    <>
      <span className="font-mono">{targetLabel(target)}</span> へのコメント
    </>
  );
  return (
    <div className="flex min-w-0 items-center gap-2">
      {open ? (
        <label htmlFor={fieldId} className="min-w-0 truncate text-small text-muted-foreground">
          {name}
        </label>
      ) : (
        <span className="min-w-0 truncate text-small text-muted-foreground">{name}</span>
      )}
      {!open && hasDraft ? (
        <span className="flex shrink-0 items-center gap-1 text-small text-muted-foreground">
          <Icon name="edit" />
          下書き
        </span>
      ) : null}
      <Button variant="ghost" size="icon" className="ml-auto size-6 shrink-0" aria-expanded={open} aria-controls={bodyId} aria-label={toggleLabel} title={toggleLabel} onClick={() => onToggleOpen?.(!open)}>
        <Icon name="chev" className={open ? "rotate-90" : "-rotate-90"} />
      </Button>
    </div>
  );
};

/** 添えた箇所（名前・選んだ文・除外する ×） */
const LocationChip = ({ loc, id, onClearLoc }: { loc: Location; id: string; onClearLoc?: () => void }) => (
  <div id={id} className="grid gap-1 rounded-control bg-muted p-2">
    <div className="flex items-center gap-1">
      <span className="flex-1 text-small font-medium">{locationLabel(loc)}</span>
      <Button variant="ghost" size="icon" aria-label="箇所を解除" title="箇所を解除" onClick={onClearLoc}>
        <Icon name="x" />
      </Button>
    </div>
    <blockquote className="m-0 line-clamp-3 text-small text-muted-foreground">{loc.quote}</blockquote>
  </div>
);

export const SendForm = ({ target, loc, body, status, count = null, detail = null, collapsed = false, label = NO_TARGET_LABEL, open = true, voice = "idle", voiceReason = null, elapsed = 0, levels = [], entered = false, onSubmit, onInput, onClearLoc, onCopyBody, onFocus, onBlur, onToggleOpen, onVoiceStart, onVoiceCancel, onVoicePause, onVoiceResume, onVoiceDone, onVoiceBlocked, formRef }: SendFormProps) => {
  const fieldId = useId();
  const messageId = `${fieldId}-msg`;
  const locId = `${fieldId}-loc`;
  const bodyId = `${fieldId}-body`;
  const folded = collapsed && target === null;
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const doneRef = useRef<HTMLButtonElement>(null);
  const submitRef = useRef<HTMLButtonElement>(null);
  useVoiceFocus(voice, fieldRef, doneRef, submitRef, status);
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
    onSubmit(target, loc, body);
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

  const fieldClass = folded ? FIELD_CLASS.folded : FIELD_CLASS.open;
  // 入力欄と、その右の「レビューに追加」（アイコンだけのボタン）の行。結果は行の下に幅いっぱいで出す
  const field = (
    <Textarea
      ref={fieldRef}
      id={fieldId}
      name="body"
      rows={1}
      value={body}
      className={cn("aria-invalid:border-st-review", fieldClass)}
      aria-label={target === null ? label : undefined}
      aria-describedby={describedByOf(folded, target !== null && loc !== null ? locId : null, messageId)}
      aria-keyshortcuts="Control+Enter"
      aria-invalid={shown === "empty" ? true : undefined}
      readOnly={fieldLocked(status === "saving", voice)}
      // 録音中は波形と入れ替えて隠す（除外しないので中身と選んだ範囲が残る）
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
    <div className="flex items-end gap-2">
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
        onDone={() => onVoiceDone?.(target, loc, body)}
        submit={
          <Button ref={submitRef} type="submit" size="icon" className="size-send disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100 aria-busy:disabled:cursor-progress pointer-coarse:size-11" aria-label="レビューに追加" title="レビューに追加（Ctrl+Enter）" pending={status === "saving"}>
            <Icon name="comment" />
          </Button>
        }
      />
    </div>
  );
  const message = folded ? null : (
    <p id={messageId} role="status" className={cn("m-0 flex items-start gap-1 text-small text-muted-foreground empty:hidden", RESULT_TONE[shown])}>
      <FormMessage voice={voice} elapsed={elapsed} status={shown} count={count} detail={detail} entered={entered} showSpinner={showSpinner} onCopy={() => onCopyBody?.(body)} />
    </p>
  );

  return (
    <form ref={formRef} noValidate data-id={target ?? undefined} data-collapsed={folded ? "" : undefined} className={cn("grid gap-1.5 border-t border-border p-3", folded && "gap-0 p-2", !open && target !== null && "py-2")} onSubmit={handleSubmit} onBlur={handleBlur}>
      {target === null ? (
        <>
          {line}
          {message}
        </>
      ) : (
        <>
          <FormHead target={target} fieldId={fieldId} bodyId={bodyId} open={open} hasDraft={body.trim() !== ""} onToggleOpen={onToggleOpen} />
          <div id={bodyId} hidden={!open} className="contents">
            {loc !== null ? <LocationChip loc={loc} id={locId} onClearLoc={onClearLoc} /> : null}
            {line}
            {message}
          </div>
        </>
      )}
    </form>
  );
};
