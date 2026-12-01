// 画面で 1 つの音声入力。録音を始めた入力欄の部品が除外されても、録音と文字起こしを続ける
import { create } from "zustand";

import { addComment, postTranscription, saveDraft, sendNow, updateComment } from "@/shared/api/generated/preview";
import { AppError } from "@/shared/core/app-error";
import { pocLog } from "@/shared/core/poc-voice-persist";
import type { Location } from "@/shared/core/records";
import { acquireWakeLock, insertAtCursor, pushLevel, RecordingError, startRecording, VOICE_TEXT, type Recording, type RecordingFailure } from "@/shared/core/voice";

/** 向けた先（項目と箇所か、返信先のスレッドか、レビュー中の書き込みの修正） */
export type VoiceDestination = { target: string | null; loc: Location | null } | { thread: string } | { review: string; thread: string | null; target: string | null };

/** 入力欄を開く画面 */
export type VoiceView = "panel" | "full" | "comments" | "thread" | "review";

/** レビュー中の書き込みの修正への向けた先か */
const isReview = (destination: VoiceDestination): destination is Extract<VoiceDestination, { review: string }> => "review" in destination;

/** 録音を始めた入力欄 */
export type VoiceInput = {
  /** 入力欄の識別 */
  key: string;
  destination: VoiceDestination;
  view: VoiceView;
  /** トップバーに出す入力欄の名前 */
  label: string;
  /** マイクを押したときの選んだ範囲 */
  selection: { start: number; end: number };
};

/** いま録音・文字起こししている入力欄 */
export type VoiceSession = VoiceInput & {
  phase: "recording" | "paused" | "transcribing";
  /** 経過の秒数 */
  elapsed: number;
  levels: number[];
  /** 録音を始めるたびに 1 進める番号 */
  ticket: number;
};

/** 文字起こしを終えた結果（`discarded` は文字起こし中に録音を捨てたため、何もしなかった。`edited` は修正の入力で書き込みを修正した）。`body` は入力欄に残す中身、`caret` は挿入した文字の後ろの位置（`inserted` だけ）、`count` は溜めた後のレビュー中の件数（`reviewed` だけ）、`entered` は Claude Code へ入力したか（`sent` だけ）、`reason` は使用できない理由（`unavailable` だけ） */
export type VoiceResult = {
  kind: "reviewed" | "sent" | "inserted" | "edited" | "failed" | "unavailable" | "discarded";
  body: string;
  caret: number | null;
  count: number | null;
  entered: boolean;
  detail: string | null;
  reason: "stopped" | "unsupported" | null;
};

/** 結果の既定の値に `kind` と変わる値を重ねる */
const resultOf = (kind: VoiceResult["kind"], body: string, patch: Partial<VoiceResult> = {}): VoiceResult => ({ kind, body, caret: null, count: null, entered: false, detail: null, reason: null, ...patch });

/** トップバーの下の音声入力の通知し */
export type VoiceNotice = { kind: "discarded" | "failed"; text: string; key: string | null };

/** 文字起こしの結果の扱い */
export type VoiceAction = "review" | "send" | "insert";

/** ✓ を押したときの入力欄 */
export type VoiceFinishInput = {
  body: string;
  start: number;
  end: number;
  action: VoiceAction | undefined;
  /** 入力欄がまだ画面にあるか */
  mounted: () => boolean;
};

type VoiceState = {
  session: VoiceSession | null;
  notice: VoiceNotice | null;
  /** 入力欄が画面に無い間に終わった結果 */
  results: Record<string, VoiceResult>;
};

const useVoiceStore = create<VoiceState>()(() => ({ session: null, notice: null, results: {} }));

/** 録音中の 1 回分（`session` が `recording`・`paused` の間だけ持つ） */
let recording: Recording | null = null;
/** 画面の消灯の抑止を解く関数（抑止していなければ null） */
let releaseWakeLock: (() => void) | null = null;
/** 経過の時間を進めるタイマー */
let timer: number | null = null;
/** 録音を始めている途中か（許可を待つ間に 2 つ目を始めない） */
let starting = false;
/** 最後に発行した番号 */
let lastTicket = 0;
/** 録音を始めた入力欄の向けた先と開く画面（通知の「入力欄を開く」で開く） */
const targets = new Map<string, Pick<VoiceInput, "destination" | "view">>();

/** 今の番号の録音中の session があるか */
const isRecording = (ticket: number): boolean => {
  const { session } = useVoiceStore.getState();
  return session?.ticket === ticket && session.phase === "recording";
};

/** 今の番号の録音中か一時停止中の session があるか（画面の消灯の抑止を保つ間） */
const isCapturing = (ticket: number): boolean => {
  const { session } = useVoiceStore.getState();
  return session?.ticket === ticket && (session.phase === "recording" || session.phase === "paused");
};

/** 画面の消灯の抑止を求める。待つ間に録音が終わった・もう抑止していたら解く */
const lock = async (ticket: number): Promise<void> => {
  const release = await acquireWakeLock();
  if (!isCapturing(ticket) || releaseWakeLock !== null) {
    release();
    return;
  }
  releaseWakeLock = release;
};

/** 画面の消灯の抑止を解く */
const unlock = (): void => {
  releaseWakeLock?.();
  releaseWakeLock = null;
};

/** 経過の時間のタイマーを止める */
const stopTimer = (): void => {
  if (timer !== null) window.clearInterval(timer);
  timer = null;
};

/** 録音を捨てて、session を空にする */
const abandon = (): void => {
  recording?.cancel();
  recording = null;
  stopTimer();
  unlock();
  useVoiceStore.setState({ session: null });
};

// 画面が見えたとき、録音中なら抑止を求め修正する（ブラウザは画面が隠れると抑止を解く）
document.addEventListener("visibilitychange", () => {
  const { session } = useVoiceStore.getState();
  if (document.visibilityState !== "visible" || (session?.phase !== "recording" && session?.phase !== "paused")) return;
  releaseWakeLock = null;
  void lock(session.ticket);
});

/** いまの音声入力 */
export const useVoiceSession = (): VoiceSession | null => useVoiceStore((state) => state.session);

/** 入力欄の分だけの音声入力（ほかの入力欄の音声入力中は `busy`） */
export const useVoiceSessionFor = (key: string): VoiceSession | "busy" | null =>
  useVoiceStore((state) => (state.session === null ? null : state.session.key === key ? state.session : "busy"));

/** トップバーの下の通知し */
export const useVoiceNotice = (): VoiceNotice | null => useVoiceStore((state) => state.notice);

/** 入力欄が画面に無い間に終わった結果 */
export const useVoiceResult = (key: string): VoiceResult | null => useVoiceStore((state) => state.results[key] ?? null);

/** session が無いときだけ録音を始め、画面の消灯の抑止を求める。始められなかった理由を返却する */
export const startVoice = async (input: VoiceInput): Promise<RecordingFailure | null> => {
  if (useVoiceStore.getState().session !== null || starting) return null;
  starting = true;
  lastTicket += 1;
  const ticket = lastTicket;
  try {
    recording = await startRecording((level) => {
      const { session } = useVoiceStore.getState();
      if (session?.ticket === ticket) useVoiceStore.setState({ session: { ...session, levels: pushLevel(session.levels, level) } });
    });
  } catch (failure) {
    if (failure instanceof RecordingError) return failure.reason;
    throw failure;
  } finally {
    starting = false;
  }
  targets.set(input.key, { destination: input.destination, view: input.view });
  useVoiceStore.setState({ session: { ...input, phase: "recording", elapsed: 0, levels: [], ticket } });
  startTimer(ticket);
  await lock(ticket);
  return null;
};

/** 1 秒ごとに経過の時間を進めるタイマーを張る（録音中の間だけ進める） */
const startTimer = (ticket: number): void => {
  stopTimer();
  timer = window.setInterval(() => {
    const { session } = useVoiceStore.getState();
    if (session !== null && isRecording(ticket)) useVoiceStore.setState({ session: { ...session, elapsed: session.elapsed + 1 } });
  }, 1000);
};

/** 録音を一時停止し、経過の時間と音量の取得を止める（画面の消灯の抑止は保つ）。録音中でなければ何もしない */
export const pauseVoice = (): void => {
  const { session } = useVoiceStore.getState();
  if (session?.phase !== "recording" || recording === null) return;
  recording.pause();
  stopTimer();
  useVoiceStore.setState({ session: { ...session, phase: "paused" } });
};

/** 一時停止した録音を続け、経過の時間を止めた値から進める。一時停止中でなければ何もしない */
export const resumeVoice = (): void => {
  const { session } = useVoiceStore.getState();
  if (session?.phase !== "paused" || recording === null) return;
  recording.resume();
  useVoiceStore.setState({ session: { ...session, phase: "recording" } });
  startTimer(session.ticket);
};

/** 録音を捨てて抑止を解く（一時停止の間の「録音を取り消す」を確認のモーダルで確定したとき） */
export const cancelVoice = (): void => {
  abandon();
};

/** 挿入した中身を設定の挙動で溜める・送信する */
const deliver = async (destination: VoiceDestination, inserted: { value: string; caret: number }, action: VoiceAction): Promise<VoiceResult> => {
  const payload = { ...destination, body: inserted.value };
  switch (action) {
    case "insert":
      return resultOf("inserted", inserted.value, { caret: inserted.caret });
    case "send":
      try {
        const sent = await sendNow(payload);
        return resultOf("sent", "", { entered: (sent.data as { entered?: boolean }).entered === true });
      } catch {
        // 送信できなかった: 挿入した中身を入力欄に残す
        return resultOf("failed", inserted.value, { detail: VOICE_TEXT.sendFailed });
      }
    case "review":
      try {
        const added = await addComment(payload);
        return resultOf("reviewed", "", { count: (added.data as { count?: number }).count ?? null });
      } catch {
        // 溜められなかった: 挿入した中身を入力欄に残す
        return resultOf("failed", inserted.value, { detail: VOICE_TEXT.reviewFailed });
      }
    default: {
      const never: never = action;
      return never;
    }
  }
};

/** 挿入した全文で、修正の入力の書き込みを「修正」と同じく修正する（`insert` は挿入だけ） */
const deliverEdit = async (destination: Extract<VoiceDestination, { review: string }>, inserted: { value: string; caret: number }, action: VoiceAction): Promise<VoiceResult> => {
  if (action === "insert") return resultOf("inserted", inserted.value, { caret: inserted.caret });
  try {
    await updateComment(destination.review, { body: inserted.value });
    return resultOf("edited", inserted.value);
  } catch (error) {
    // 修正できなかった: 挿入した中身と位置を入力欄に残す
    return resultOf("failed", inserted.value, { caret: inserted.caret, detail: error instanceof AppError ? error.message : VOICE_TEXT.editFailed });
  }
};

/** 失敗した段階（入力欄が画面に無い間の通知の文を選ぶ） */
type VoiceStage = "transcribe" | "edit" | VoiceAction;

/** 録った音声を文字起こしし、挿入して設定の挙動で溜める・送信する */
const transcribeAndDeliver = async ({ audio, destination, input, alive }: { audio: Blob; destination: VoiceDestination; input: VoiceFinishInput; alive: () => boolean }): Promise<{ result: VoiceResult; stage: VoiceStage }> => {
  let text: string;
  try {
    const response = await postTranscription(audio, { headers: { "Content-Type": audio.type } });
    text = (response.data as { text: string }).text;
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 503) {
      const reason = (error.body as { reason?: "stopped" | "unsupported" } | null)?.reason ?? "stopped";
      return { result: resultOf("unavailable", input.body, { reason, detail: error.message }), stage: "transcribe" };
    }
    return { result: resultOf("failed", input.body, { detail: error instanceof AppError ? error.message : VOICE_TEXT.failed }), stage: "transcribe" };
  }
  // 文字起こしの間に録音を捨てた（行き先が削除された）: 溜めも送信もしない
  if (!alive()) return { result: resultOf("discarded", input.body), stage: "transcribe" };
  // 話し声が無かった: 溜めも送信もしない
  if (text.trim() === "") return { result: resultOf("failed", input.body, { detail: VOICE_TEXT.failed }), stage: "transcribe" };
  const action = input.action ?? "review";
  const inserted = insertAtCursor(input.body, input.start, input.end, text);
  // 修正の入力は設定の挙動で書き込みを修正するか、挿入だけにする
  if (isReview(destination)) return { result: await deliverEdit(destination, inserted, action), stage: "edit" };
  return { result: await deliver(destination, inserted, action), stage: action };
};

/** 入力欄が画面に無い間に失敗したときの通知の文 */
const awayText = (stage: VoiceStage, label: string): string =>
  stage === "review" ? VOICE_TEXT.awayReviewFailed(label) : stage === "send" ? VOICE_TEXT.awaySendFailed(label) : stage === "edit" ? VOICE_TEXT.awayEditFailed(label) : VOICE_TEXT.awayTranscribeFailed(label);

/** 文字起こしを終える。入力欄が画面に無い間に終わったら下書きへ適用し、失敗だけを通知する */
export const finishVoice = async (input: VoiceFinishInput): Promise<VoiceResult> => {
  const { session } = useVoiceStore.getState();
  const current = recording;
  if (session === null || (session.phase !== "recording" && session.phase !== "paused") || current === null) return resultOf("failed", input.body, { detail: VOICE_TEXT.failed });
  recording = null;
  stopTimer();
  unlock();
  useVoiceStore.setState({ session: { ...session, phase: "transcribing" } });
  const audio = await current.stop();
  const alive = (): boolean => useVoiceStore.getState().session?.ticket === session.ticket;
  pocLog("finish-voice-start", `mounted=${String(input.mounted())} visibility=${document.visibilityState}`);
  const transcribed = await transcribeAndDeliver({ audio, destination: session.destination, input, alive });
  pocLog("finish-voice-end", `kind=${transcribed.result.kind} alive=${String(alive())} mounted=${String(input.mounted())} visibility=${document.visibilityState}`);
  // 溜める・送信する間に録音を捨てた: 下書きも通知も適用しない
  if (!alive()) return resultOf("discarded", input.body);
  const { result, stage } = transcribed;
  useVoiceStore.setState({ session: null });
  if (input.mounted()) return result;
  // 画面に無い間に修正できた: 修正の入力を開き直したときに入れるものは無い
  if (result.kind === "edited") return result;
  // 修正の入力の結果は下書きへ適用しない（修正の入力を開き直したときに適用する）
  if (result.kind !== "unavailable" && !isReview(session.destination)) {
    try {
      await saveDraft({ ...session.destination, body: result.body });
    } catch {
      // 下書きを保てない（サーバーが止まった・届かない）: 結果と通知は適用して続ける
    }
  }
  useVoiceStore.setState((state) => ({
    results: { ...state.results, [session.key]: result },
    notice: result.kind === "failed" || result.kind === "unavailable" ? { kind: "failed", text: awayText(stage, session.label), key: session.key } : state.notice,
  }));
  return result;
};

/** 向けた先の ID（通知しに出す） */
const destinationId = (destination: VoiceDestination): string => {
  if (isReview(destination)) return destination.review;
  return "thread" in destination ? destination.thread : (destination.target ?? "");
};

/** 結果のうち、条件に該当する修正の入力の分を削除する */
const dropReviewResults = (drop: (destination: Extract<VoiceDestination, { review: string }>) => boolean): void => {
  useVoiceStore.setState((state) => ({
    results: Object.fromEntries(
      Object.entries(state.results).filter(([key]) => {
        const destination = targets.get(key)?.destination;
        return destination === undefined || !isReview(destination) || !drop(destination);
      }),
    ),
  }));
};

/** 記録を再読み込みしたとき、向けた先の項目・スレッド・レビュー中の書き込みが無ければ録音を捨てて通知し、無くなった書き込みの修正の結果も削除する */
export const discardVoice = (exists: (destination: VoiceDestination) => boolean): void => {
  dropReviewResults((destination) => !exists(destination));
  const { session } = useVoiceStore.getState();
  if (session === null || exists(session.destination)) return;
  pocLog("discard-voice", JSON.stringify(session.destination));
  abandon();
  useVoiceStore.setState({ notice: { kind: "discarded", text: VOICE_TEXT.discarded(destinationId(session.destination)), key: null } });
};

/** 削除・送信した書き込みの修正の入力の録音と結果を、再読み込みを待たずに捨てる（録音・文字起こし中なら通知する） */
export const discardReviewVoice = (ids: readonly string[]): void => {
  dropReviewResults((destination) => ids.includes(destination.review));
  const { session } = useVoiceStore.getState();
  if (session === null || !isReview(session.destination) || !ids.includes(session.destination.review)) return;
  abandon();
  useVoiceStore.setState({ notice: { kind: "discarded", text: VOICE_TEXT.discarded(session.destination.review), key: null } });
};

/** 画面で録音中か、結果を待っている修正の入力の書き込みの ID（無ければ null） */
export const voiceEditingOf = (view: VoiceView): string | null => {
  const { session, results } = useVoiceStore.getState();
  if (session !== null && session.view === view && isReview(session.destination)) return session.destination.review;
  for (const key of Object.keys(results)) {
    const target = targets.get(key);
    if (target !== undefined && target.view === view && isReview(target.destination)) return target.destination.review;
  }
  return null;
};

/** 入力欄の向けた先と開く画面（録音を始めていない入力欄は null） */
export const voiceTargetOf = (key: string): Pick<VoiceInput, "destination" | "view"> | null => targets.get(key) ?? null;

/** 通知を閉じる */
export const dismissVoiceNotice = (): void => {
  useVoiceStore.setState({ notice: null });
};

/** 入力欄が画面に無い間の結果を受け取って削除する */
export const takeVoiceResult = (key: string): VoiceResult | null => {
  const result = useVoiceStore.getState().results[key];
  if (result === undefined) return null;
  useVoiceStore.setState((state) => ({ results: Object.fromEntries(Object.entries(state.results).filter(([name]) => name !== key)) }));
  return result;
};

/** 状態が変わるたびに呼ぶ関数を登録し、やめる関数を返却する（React の外から購読する） */
export const subscribeVoice = (listener: () => void): (() => void) => useVoiceStore.subscribe(listener);

/** 今の状態（テストと React の外から読み込む） */
export const readVoiceState = (): VoiceState => useVoiceStore.getState();

/** 録音を捨てて初めの状態に戻す（テスト） */
export const resetVoiceStore = (): void => {
  abandon();
  starting = false;
  targets.clear();
  useVoiceStore.setState({ session: null, notice: null, results: {} });
};
