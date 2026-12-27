// コメント・返信の入力の録音と、カーソルの位置への挿入
import { claudeMdIdOf } from "@/shared/core/claude-md";
import { ruleKeyOf } from "@/shared/core/edits";
import type { VoiceDestination } from "@/shared/stores/voice-store";

/** `MediaRecorder.isTypeSupported` が真の最初の形式で録る */
export const VOICE_MIME_TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"] as const;

/** 録音の終え方。`insert` は文字起こしの結果を入力欄へ挿入するのみ、`submit` は挿入した全文のレビュー中への追加（修正の入力では修正）まで済ませる */
export type VoiceFinish = "insert" | "submit";

/** サーバーが返却しない理由の文 */
export const VOICE_TEXT = {
  noMicrophone: "このページではマイクを使用できません。HTTPS か localhost の URL で開いてください。",
  denied: "マイクを使用できませんでした。ブラウザの設定でこのページのマイクを許可してください。",
  failed: "文字起こしできませんでした。もう一度お試しください。",
  addFailed: "レビューに追加できませんでした。文字起こしの結果は入力欄に残しています。",
  busy: "ほかの入力欄で音声入力中のため、音声で入力できません。",
  discarded: (id: string) => `${id} が削除されたため、録音を破棄しました。`,
  awayAddFailed: (label: string) => `${label}をレビューに追加できませんでした。文字起こしの結果は入力欄に残しています。`,
  awayTranscribeFailed: (label: string) => `${label}の文字起こしができませんでした。もう一度お試しください。`,
  editFailed: "修正できませんでした。文字起こしの結果は入力欄に残しています。",
  awayEditFailed: (label: string) => `${label}ができませんでした。文字起こしの結果は入力欄に残しています。`,
  restorable: ({ label, elapsed }: { label: string; elapsed: string }) => `${label}の録音（${elapsed}）が残っています。入力欄を開いて文字起こしするか破棄してください。`,
  orphan: ({ id, elapsed }: { id: string; elapsed: string }) => `${id} が無くなったため、残っている録音（${elapsed}）を入れる入力欄がありません。文字起こしして結果をコピーするか、破棄してください。`,
  orphanTranscribing: ({ id, elapsed }: { id: string; elapsed: string }) => `${id} が無くなったため、残っている録音（${elapsed}）を入れる入力欄がありません。文字起こししています。`,
  orphanFailed: (elapsed: string) => `残っている録音（${elapsed}）を文字起こしできませんでした。録音は残しています。もう一度文字起こしするか、破棄してください。`,
  orphanResult: "残っていた録音を文字起こししました。結果をコピーして、ほかの入力欄に貼り付けてください。",
  notSaved: "この端末に録音を残せないため、ページが読み込み直されると録音が失われます。",
  restoredBusy: "残っている録音があるため、新しく録音できません。先に文字起こしするか破棄してください。",
  playbackBlocked: "録音中のため、動画・音声を再生できません。録音を終えてから再生してください。",
  stalled: ({ label, elapsed }: { label: string; elapsed: string }) => `${label}の録音が途切れました。途切れるまでの録音（${elapsed}）は残っています。入力欄を開いて文字起こしするか破棄してください。`,
} as const;

/** `MediaRecorder.start(timeslice)` で録音を区切る間隔（ミリ秒）。読み込み直されたときに失うのは最後の 1 区切り分 */
export const VOICE_CHUNK_MS = 1000;

/** 録音中に断片が届かなければ録音が途切れたとみなすまでのミリ秒（非機能要件『録音の途切れの待ち時間』） */
export const VOICE_STALL_MS = 10000;

/** 録音中の 1 回分。`stop` と `cancel` のどちらかを 1 回だけ呼ぶ */
export type Recording = {
  /** 録音を止め、マイクのトラックを全て止めて、録った音声を返却する（一時停止を挟んだ録音は前と後を続けた 1 つの音声） */
  stop: () => Promise<Blob>;
  /** 録音を止めて捨て、マイクのトラックを全て止める */
  cancel: () => void;
  /** 録音を一時停止し、音量を取るのをやめる（マイクのトラックは止めない） */
  pause: () => void;
  /** 一時停止した録音を続け、音量を取るのを再開する */
  resume: () => void;
  /** 録音を止めずに、それまでに受けた断片をつないだ音声を返却する（止められた `MediaRecorder` の `stop` は終わらないため） */
  collected: () => Blob;
  /** 録音の型（`MediaRecorder.mimeType`）。区切った断片をつなぐときの型 */
  mimeType: string;
};

/** 録音を始められなかった理由（許可の拒否 / それ以外） */
export type RecordingFailure = "denied" | "no-microphone";

/** 録音を始められなかったときに投げるエラー */
export class RecordingError extends Error {
  readonly reason: RecordingFailure;

  constructor(reason: RecordingFailure) {
    super(reason);
    this.name = "RecordingError";
    this.reason = reason;
  }
}

/** navigator.mediaDevices.getUserMedia と MediaRecorder を持つかを返却する */
export const micSupported = (): boolean =>
  typeof (navigator.mediaDevices as MediaDevices | undefined)?.getUserMedia === "function" && typeof (globalThis as { MediaRecorder?: unknown }).MediaRecorder === "function";

/** 録音中にマイクの音量を取って波形の棒を 1 本足す間隔（ミリ秒）。fftSize 2048 が 48 kHz で 1 回に確認する長さ（約 43 ms）以上 */
export const WAVE_SAMPLE_MS = 50;

/** 波形に持つ音量の数の上限。詳細の全画面の幅の上限 1600px ÷ 棒の最も狭い間隔 4px */
export const WAVE_LEVELS_MAX = 400;

/** 波形の時間軸の値（128 が無音）の 128 からの差の最大を 0〜1 の音量にする */
const levelOf = (values: Uint8Array): number => {
  let peak = 0;
  for (const value of values) peak = Math.max(peak, Math.abs(value - 128));
  return Math.min(peak / 128, 1);
};

/** 音量の取り込み。`pause` と `resume` で取るのを止めて再開し、`stop` で止めて音声の処理を閉じる */
type LevelWatch = { pause: () => void; resume: () => void; stop: () => void };

/** マイクの音量を WAVE_SAMPLE_MS ごとに取って通知し始める（AudioContext が無ければ何もしない） */
const watchLevels = ({ stream, onLevel }: { stream: MediaStream; onLevel: (level: number) => void }): LevelWatch => {
  const Context = (globalThis as { AudioContext?: typeof AudioContext }).AudioContext;
  if (Context === undefined) return { pause: () => {}, resume: () => {}, stop: () => {} };
  const context = new Context();
  const analyser = context.createAnalyser();
  analyser.fftSize = 2048;
  context.createMediaStreamSource(stream).connect(analyser);
  const values = new Uint8Array(analyser.fftSize);
  let timer: number | null = null;
  const resume = (): void => {
    if (timer !== null) return;
    timer = window.setInterval(() => {
      analyser.getByteTimeDomainData(values);
      onLevel(levelOf(values));
    }, WAVE_SAMPLE_MS);
  };
  const pause = (): void => {
    if (timer === null) return;
    window.clearInterval(timer);
    timer = null;
  };
  resume();
  return {
    pause,
    resume,
    stop: () => {
      pause();
      void context.close();
    },
  };
};

/** 音量の並びの末尾に 1 つ追加し、WAVE_LEVELS_MAX を超えた古いものを先頭から捨てた新規の並びを返却する */
export const pushLevel = ({ levels, level }: { levels: readonly number[]; level: number }): number[] => {
  const next = [...levels, Math.min(Math.max(level, 0), 1)];
  return next.length > WAVE_LEVELS_MAX ? next.slice(next.length - WAVE_LEVELS_MAX) : next;
};

/** 波形の縦の棒 1 本の幅（CSS ピクセル） */
export const WAVE_BAR_WIDTH = 3;

/** 波形の隣り合う棒のすき間（CSS ピクセル） */
export const WAVE_BAR_GAP = 2;

/** 無音でも棒が見える高さ（CSS ピクセル） */
export const WAVE_BAR_MIN_HEIGHT = 2;

/** 波形の棒の四隅の角丸の半径（CSS ピクセル） */
export const WAVE_BAR_RADIUS = 1;

/** キャンバスの CSS の大きさと、CSS ピクセル 1 つあたりの画素の数 */
type WaveSize = { width: number; height: number; scale: number };

/** 音量の並びを、右端を最新の音量にした縦の棒の並びとしてキャンバスに描く。左端からはみ出す棒は描かない */
export const drawWave = ({ context, levels, size, color }: { context: CanvasRenderingContext2D; levels: readonly number[]; size: WaveSize; color: string }): void => {
  const { width, height, scale } = size;
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.clearRect(0, 0, width, height);
  context.beginPath();
  for (let index = levels.length - 1, x = width - WAVE_BAR_WIDTH; index >= 0 && x + WAVE_BAR_WIDTH > 0; index -= 1, x -= WAVE_BAR_WIDTH + WAVE_BAR_GAP) {
    const barHeight = Math.max(WAVE_BAR_MIN_HEIGHT, (levels[index] ?? 0) * height);
    context.roundRect(x, (height - barHeight) / 2, WAVE_BAR_WIDTH, barHeight, WAVE_BAR_RADIUS);
  }
  context.fillStyle = color;
  context.fill();
};

/** マイクの許可を得て録音を始め、録音を返却する。録音中は onLevel に音量を、VOICE_CHUNK_MS ごとと一時停止のときに onChunk に区切った断片を通知する。許可の拒否は `reason` が `denied`、それ以外は `no-microphone` の `RecordingError` で断る */
export const startRecording = async ({ onLevel, onChunk }: { onLevel: (level: number) => void; onChunk?: (chunk: Blob) => void }): Promise<Recording> => {
  if (!micSupported()) throw new RecordingError("no-microphone");
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (error) {
    // 許可を拒否した: 許可が要る旨を出す。それ以外（マイクが無いなど）は使用できない旨を出す
    const name = error instanceof DOMException ? error.name : "";
    throw new RecordingError(name === "NotAllowedError" || name === "SecurityError" ? "denied" : "no-microphone");
  }
  const mimeType = VOICE_MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type));
  const recorder = new MediaRecorder(stream, mimeType === undefined ? undefined : { mimeType });
  const chunks: Blob[] = [];
  let keep = true;
  recorder.addEventListener("dataavailable", (event: BlobEvent) => {
    if (!keep) return;
    chunks.push(event.data);
    onChunk?.(event.data);
  });
  const levels = watchLevels({ stream, onLevel });
  const release = (): void => {
    levels.stop();
    for (const track of stream.getTracks()) track.stop();
  };
  recorder.start(VOICE_CHUNK_MS);
  return {
    mimeType: recorder.mimeType,
    stop: () =>
      new Promise<Blob>((resolve) => {
        recorder.addEventListener("stop", () => {
          release();
          resolve(new Blob(chunks, { type: recorder.mimeType }));
        });
        recorder.stop();
      }),
    cancel: () => {
      keep = false;
      recorder.stop();
      release();
    },
    pause: () => {
      // 一時停止の間に読み込み直されても、その時点までの音声を残せるように区切る
      recorder.requestData();
      recorder.pause();
      levels.pause();
    },
    resume: () => {
      recorder.resume();
      levels.resume();
    },
    collected: () => new Blob(chunks, { type: recorder.mimeType }),
  };
};

/** 入力欄の中身の選んだ範囲を文字で置き換え、中身と挿入した文字の後ろの位置を返却する（範囲を超える位置は末尾にそろえる） */
export const insertAtCursor = ({ value, start, end, text }: { value: string; start: number; end: number; text: string }): { value: string; caret: number } => {
  const from = Math.min(start, value.length);
  const to = Math.min(Math.max(end, from), value.length);
  return { value: `${value.slice(0, from)}${text}${value.slice(to)}`, caret: from + text.length };
};

/** 秒数を `m:ss` にする */
export const formatElapsed = (seconds: number): string => {
  // 読み込む前の動画の長さ（NaN・Infinity）は 0 秒として出す
  const whole = Number.isFinite(seconds) ? Math.floor(seconds) : 0;
  return `${String(Math.floor(whole / 60))}:${String(whole % 60).padStart(2, "0")}`;
};

/** 画面の消灯の抑止（ブラウザの Screen Wake Lock）。持たない環境では undefined */
type WakeLockApi = { request: (type: "screen") => Promise<{ release: () => Promise<void> }> };

/** 画面の消灯の抑止を求め、解く関数を返却する。持たない・断られたときは何もしない関数を返却する */
export const acquireWakeLock = async (): Promise<() => void> => {
  const wakeLock = (navigator as { wakeLock?: WakeLockApi }).wakeLock;
  if (wakeLock === undefined) return () => {};
  try {
    const sentinel = await wakeLock.request("screen");
    let released = false;
    return () => {
      if (released) return;
      released = true;
      void sentinel.release();
    };
  } catch {
    // 断られた（画面が見えていない・利用者のエージェントの方針）: 録音はそのまま続ける
    return () => {};
  }
};

/** 項目の ID・CLAUDE.md の向け先（一覧を取得するまでは null）・スレッドの ID（レビュー中の書き込みの ID を含む）の集まりから、録音の行き先があるかを返却する関数を作る */
export const voiceDestinationExists =
  ({ itemIds, claudeMdTargets = null, threadIds }: { itemIds: ReadonlySet<string>; claudeMdTargets?: ReadonlySet<string> | null; threadIds: ReadonlySet<string> }) =>
  (destination: VoiceDestination): boolean => {
    // 修正の入力はレビュー中の書き込みがあるか
    if ("review" in destination) return threadIds.has(destination.review);
    if ("thread" in destination) return threadIds.has(destination.thread);
    // 項目を指さない入力と、ワークスペースの直下の 2 つのファイルは、常にある
    if (destination.target === null || ruleKeyOf(destination.target) !== null) return true;
    // ほかの CLAUDE.md は、一覧を取得するまで（取得に失敗した間を含む）はあるものとする
    if (claudeMdIdOf(destination.target) !== null) return claudeMdTargets === null || claudeMdTargets.has(destination.target);
    return itemIds.has(destination.target);
  };
