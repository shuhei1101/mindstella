// 画面で 1 つの音声入力。録音を始めた入力欄の部品が削除されても、録音と文字起こしを続ける
import { create } from "zustand";

import { logReload, type ReloadLogContext } from "@/shared/adapters/reload-log";
import { beginPersist, isOutdatedRuleRecording, listPersisted, loadPersistedAudio, removePersisted, type PersistedRecording, type PersistHandle, type PersistProgress } from "@/shared/adapters/voice-persist";
import { addComment, postTranscription, saveDraft, updateComment } from "@/shared/api/generated/preview";
import { AppError } from "@/shared/core/app-error";
import type { Location } from "@/shared/core/records";
import { acquireWakeLock, formatElapsed, insertAtCursor, pushLevel, RecordingError, startRecording, VOICE_TEXT, type Recording, type RecordingFailure, type VoiceFinish } from "@/shared/core/voice";
import { workspaceIdOf } from "@/shared/core/workspace-path";
import { waitLimitMs } from "@/shared/core/wait-limits";

/** 向けた先（項目と箇所か、返信先のスレッドか、レビュー中の書き込みの修正） */
export type VoiceDestination = { target: string | null; loc: Location | null } | { thread: string } | { review: string; thread: string | null; target: string | null };

/** 入力欄を開く画面 */
export type VoiceView = "panel" | "full" | "comments" | "thread" | "review";

/** レビュー中の書き込みの修正への向けた先か */
const isReview = (destination: VoiceDestination): destination is Extract<VoiceDestination, { review: string }> => "review" in destination;

/** 録音を始めた入力欄 */
type VoiceInput = {
  /** 入力欄の識別 */
  key: string;
  destination: VoiceDestination;
  view: VoiceView;
  /** トップバーに出す入力欄の名前 */
  label: string;
  /** マイクを押したときの入力欄の文字（再読み込みで戻した録音は null） */
  body: string | null;
  /** マイクを押したときの選んだ範囲 */
  selection: { start: number; end: number };
};

/** 読み込み直した後に戻した録音（`orphan` は行き先が無いか） */
type RestoredVoice = { recording: PersistedRecording; release: () => void; orphan: boolean };

/** いま録音・文字起こししている入力欄（`restored` は読み込み直した後に残っている録音、`stalled` は録音が途切れた） */
type VoiceSession = VoiceInput & {
  phase: "recording" | "paused" | "transcribing" | "restored" | "stalled";
  /** 録音を終えるときに押したボタン（`phase` が `transcribing` のときだけ持つ） */
  finishing: VoiceFinish | null;
  /** 経過の秒数 */
  elapsed: number;
  levels: number[];
  /** 録音を始めるたびに 1 進める番号 */
  ticket: number;
  /** 戻した録音（戻した録音でなければ null） */
  restored: RestoredVoice | null;
  /** 録音が途切れたときに取り出した途切れるまでの音声（`phase` が `stalled` のときだけ持つ） */
  stalledAudio: Blob | null;
};

/** 文字起こしを終えた結果（`discarded` は文字起こし中に録音を捨てたため、何もしなかった。`edited` は修正の入力で書き込みを修正した）。`body` は入力欄に残す中身、`caret` は挿入した文字の後ろの位置（`inserted` だけ）、`count` は溜めた後のレビュー中の件数（`added` だけ）、`reason` は使用できない理由（`unavailable` だけ） */
export type VoiceResult = {
  kind: "added" | "inserted" | "edited" | "failed" | "unavailable" | "discarded";
  body: string;
  caret: number | null;
  count: number | null;
  detail: string | null;
  reason: "stopped" | "unsupported" | null;
};

/** 結果の既定の値に `kind` と変わる値を重ねる */
const resultOf = ({ kind, body, patch = {} }: { kind: VoiceResult["kind"]; body: string; patch?: Partial<VoiceResult> }): VoiceResult => ({ kind, body, caret: null, count: null, detail: null, reason: null, ...patch });

/** トップバーの下の音声入力の通知（`orphan-result` は文字起こしの結果を `result` に持つ） */
type VoiceNotice = {
  kind: "discarded" | "failed" | "restorable" | "orphan" | "orphan-transcribing" | "orphan-failed" | "orphan-result" | "not-saved" | "playback-blocked" | "stalled";
  text: string;
  key: string | null;
  result?: string;
};

/** 録音を終えるボタンを押したときの入力欄 */
type VoiceFinishInput = {
  body: string;
  start: number;
  end: number;
  /** 押した終え方 */
  finish: VoiceFinish;
  /** 入力欄がまだ画面にあるか */
  mounted: () => boolean;
  /** レビュー中の書き込みを再読み込みし、完了を待つ */
  refreshComments: () => Promise<void>;
};

type VoiceState = {
  session: VoiceSession | null;
  notice: VoiceNotice | null;
  /** 入力欄が画面に無い間に終わった結果 */
  results: Record<string, VoiceResult>;
  /** 録音していた書き込みへの切り替えで閉じた修正の入力に、入力していた文字（レビュー中の書き込みの ID ごと） */
  reviewBodies: Record<string, string>;
  /** 最後に受けた、録音していた入力欄を開く要求（参照が変わったことを購読へ通知する） */
  opening: Pick<VoiceInput, "destination" | "view"> | null;
};

const useVoiceStore = create<VoiceState>()(() => ({ session: null, notice: null, results: {}, reviewBodies: {}, opening: null }));

/** 録音中・一時停止中か（本文の動画・音声を再生させない間） */
const isCapturingPhase = (session: VoiceSession | null): boolean => session?.phase === "recording" || session?.phase === "paused";

// 録音を終えたら（文字起こし・取り消し・失敗・捨てた・途切れ）、録音中の再生を止めた通知を閉じる
useVoiceStore.subscribe((state) => {
  if (state.notice?.kind === "playback-blocked" && !isCapturingPhase(state.session)) useVoiceStore.setState({ notice: null });
});

/** 録音中の 1 回分（`session` が `recording`・`paused` の間だけ持つ） */
let recording: Recording | null = null;
/** 画面の消灯の抑止を解く関数（抑止していなければ null） */
let releaseWakeLock: (() => void) | null = null;
/** 経過の時間を進めるタイマー */
let timer: number | null = null;
/** 録音の途切れの見張り（`recording_sec` の上限の間に断片が届かなければ途切れたとみなす） */
let stallTimer: number | null = null;
/** 録音を始めている途中か（許可を待つ間に 2 つ目を始めない） */
let starting = false;
/** 最後に発行した番号 */
let lastTicket = 0;
/** 録音を始めた入力欄の向けた先と開く画面（通知の「入力欄を開く」で開く） */
const targets = new Map<string, Pick<VoiceInput, "destination" | "view">>();
/** 録音中の録音を端末に残すハンドル（残せないときは null に解決する）と、解決した後の端末の録音の ID */
let persist: { ticket: number; handle: Promise<PersistHandle | null>; id: string | null } | null = null;
/** 最後に残っている録音を戻したときのワークスペースと行き先の有無（次の戻す対象を取るときに使用する） */
let restoreContext: { workspace: string; exists: (destination: VoiceDestination) => boolean } | null = null;

/** 録音を端末に残せない旨を通知する */
const noticeNotSaved = (): void => {
  useVoiceStore.setState({ notice: { kind: "not-saved", text: VOICE_TEXT.notSaved, key: null } });
};

/** 今の番号の録音の段階と経過の秒数 */
const progressOf = (ticket: number): PersistProgress | null => {
  const { session } = useVoiceStore.getState();
  if (session?.ticket !== ticket || (session.phase !== "recording" && session.phase !== "paused")) return null;
  return { phase: session.phase, elapsed: session.elapsed };
};

/** 端末に残せなくなった記録を残した録音の handle（録音 1 回につき 1 件だけ記録する） */
const persistStopLogged = new WeakSet<PersistHandle>();

/** 区切った断片を端末に残す。残せなくなったら通知する（録音は続ける） */
const persistChunk = async ({ ticket, chunk }: { ticket: number; chunk: Blob }): Promise<void> => {
  const current = persist;
  if (current?.ticket !== ticket) return;
  const handle = await current.handle;
  if (handle === null) return;
  const result = await handle.append({ chunk, progress: progressOf(ticket) ?? { phase: "recording", elapsed: 0 } });
  if (result !== "saved" && !persistStopLogged.has(handle)) {
    persistStopLogged.add(handle);
    logReload({ event: "persist_stop", detail: { result } });
  }
  if (result !== "saved" && persist === current) noticeNotSaved();
};

/** 端末の録音の段階と経過の秒数を書き換える */
const persistProgress = (ticket: number): void => {
  const current = persist;
  const progress = progressOf(ticket);
  if (current?.ticket !== ticket || progress === null) return;
  void current.handle.then((handle) => handle?.update(progress));
};

/** 録音中の録音を端末から削除する */
const dropPersist = (): void => {
  const current = persist;
  persist = null;
  void current?.handle.then((handle) => handle?.remove());
};

/** 戻した録音を端末から削除し、ロックを解く */
const dropRestored = (restored: RestoredVoice): void => {
  void removePersisted({ id: restored.recording.id }).finally(restored.release);
};

/** 次の戻す対象を取る */
const restoreNext = (): void => {
  if (restoreContext !== null) void restoreVoice({ workspace: restoreContext.workspace, exists: restoreContext.exists });
};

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

/** 途切れの見張りを止める */
const disarmStall = (): void => {
  if (stallTimer !== null) window.clearTimeout(stallTimer);
  stallTimer = null;
};

/** 途切れの見張りを張り直す */
const armStall = (ticket: number): void => {
  disarmStall();
  stallTimer = window.setTimeout(() => {
    stallTimer = null;
    stallVoice(ticket);
  }, waitLimitMs("recording_sec"));
};

/** 録音が途切れた: 途切れるまでの音声を取り出してマイクを解き、端末の録音を残して通知する。遅れて届く断片は番号を進めて捨てる */
const stallVoice = (ticket: number): void => {
  const { session } = useVoiceStore.getState();
  const current = recording;
  if (session === null || !isRecording(ticket) || current === null) return;
  // 止められた MediaRecorder の stop は stop イベントを待ち続けるため、止めずに断片をつなぐ
  const stalledAudio = current.collected();
  current.cancel();
  recording = null;
  stopTimer();
  unlock();
  const kept = persist;
  void kept?.handle.then((handle) => handle?.update({ phase: "paused", elapsed: session.elapsed }));
  lastTicket += 1;
  if (kept !== null) persist = { ...kept, ticket: lastTicket };
  useVoiceStore.setState({
    session: { ...session, phase: "stalled", ticket: lastTicket, stalledAudio },
    notice: { kind: "stalled", text: VOICE_TEXT.stalled({ label: session.label, elapsed: formatElapsed(session.elapsed) }), key: session.key },
  });
  logReload({ event: "recording_stall", detail: { elapsed: session.elapsed } });
};

/** 録音を捨てて端末の録音も削除し、session を空にする */
const abandon = (): void => {
  const { session } = useVoiceStore.getState();
  recording?.cancel();
  recording = null;
  disarmStall();
  stopTimer();
  unlock();
  dropPersist();
  if (session?.restored) dropRestored(session.restored);
  useVoiceStore.setState({ session: null });
};

// 画面が見えたとき、録音中なら抑止を再要求する（ブラウザは画面が隠れると抑止を解く）
document.addEventListener("visibilitychange", () => {
  const { session } = useVoiceStore.getState();
  if (document.visibilityState !== "visible" || (session?.phase !== "recording" && session?.phase !== "paused")) return;
  releaseWakeLock = null;
  void lock(session.ticket);
});

/** いまの音声入力 */
export const useVoiceSession = (): VoiceSession | null => useVoiceStore((state) => state.session);

/** 入力欄の分だけの音声入力（ほかの入力欄の音声入力中は `busy`、ほかの入力欄に残っている録音があるときは `restored-busy`） */
export const useVoiceSessionFor = (key: string): VoiceSession | "busy" | "restored-busy" | null =>
  useVoiceStore((state) => {
    if (state.session === null) return null;
    if (state.session.key === key) return state.session;
    return state.session.phase === "restored" || state.session.phase === "stalled" ? "restored-busy" : "busy";
  });

/** 本文の動画・音声を再生させないか（録音中・一時停止中） */
export const useVoiceMediaBlocked = (): boolean => useVoiceStore((state) => isCapturingPhase(state.session));

/** 録音中・一時停止の間に本文の動画・音声の再生を押したことを通知する（押すたびに出し直す）。それ以外は何もしない */
export const blockVoicePlayback = (): void => {
  if (!isCapturingPhase(useVoiceStore.getState().session)) return;
  useVoiceStore.setState({ notice: { kind: "playback-blocked", text: VOICE_TEXT.playbackBlocked, key: null } });
};

/** トップバーの下の通知 */
export const useVoiceNotice = (): VoiceNotice | null => useVoiceStore((state) => state.notice);

/** session が無いときだけ録音を始め、画面の消灯の抑止を求める。始められなかった理由を返却する */
export const startVoice = async (input: VoiceInput): Promise<RecordingFailure | null> => {
  if (useVoiceStore.getState().session !== null || starting) return null;
  starting = true;
  lastTicket += 1;
  const ticket = lastTicket;
  try {
    recording = await startRecording(
      { onLevel: (level) => {
        const { session } = useVoiceStore.getState();
        if (session?.ticket === ticket) useVoiceStore.setState({ session: { ...session, levels: pushLevel({ levels: session.levels, level }) } });
      }, onChunk: (chunk) => {
        if (isRecording(ticket)) armStall(ticket);
        void persistChunk({ ticket, chunk });
      } },
    );
  } catch (failure) {
    if (failure instanceof RecordingError) return failure.reason;
    throw failure;
  } finally {
    starting = false;
  }
  targets.set(input.key, { destination: input.destination, view: input.view });
  useVoiceStore.setState({ session: { ...input, phase: "recording", finishing: null, elapsed: 0, levels: [], ticket, restored: null, stalledAudio: null } });
  logReload({ event: "recording_start" });
  const handle = beginPersist({ meta: { workspace: workspaceIdOf(), key: input.key, destination: input.destination, view: input.view, label: input.label, selection: input.selection, mimeType: recording.mimeType } }).then((begun) => {
    if (begun === null) logReload({ event: "persist_stop", detail: { result: "unavailable" } });
    if (begun === null && persist?.ticket === ticket) noticeNotSaved();
    if (begun !== null && persist?.ticket === ticket) persist = { ...persist, id: begun.id };
    return begun;
  });
  persist = { ticket, handle, id: null };
  startTimer(ticket);
  armStall(ticket);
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
  disarmStall();
  useVoiceStore.setState({ session: { ...session, phase: "paused" } });
  logReload({ event: "recording_pause", detail: { elapsed: session.elapsed } });
  persistProgress(session.ticket);
};

/** 一時停止した録音を続け、経過の時間を止めた値から進める。一時停止中でなければ何もしない */
export const resumeVoice = (): void => {
  const { session } = useVoiceStore.getState();
  if (session?.phase !== "paused" || recording === null) return;
  recording.resume();
  useVoiceStore.setState({ session: { ...session, phase: "recording" } });
  logReload({ event: "recording_resume", detail: { elapsed: session.elapsed } });
  startTimer(session.ticket);
  armStall(session.ticket);
  persistProgress(session.ticket);
};

/** 録音を捨てて抑止を解き、端末の録音も削除する（一時停止の間の「録音を取り消す」・残っている録音の破棄を確認のモーダルで確定したとき）。残っている録音を破棄したら、次の戻す対象を取る */
export const cancelVoice = (): void => {
  const { session, notice } = useVoiceStore.getState();
  const restored = session?.phase === "restored";
  logReload({ event: "recording_cancel", detail: { phase: session?.phase ?? null } });
  abandon();
  if (session?.phase === "stalled" && notice?.kind === "stalled") useVoiceStore.setState({ notice: null });
  if (!restored) return;
  useVoiceStore.setState({ notice: null });
  restoreNext();
};

/** 挿入した全文をレビュー中に溜め、一覧の再読み込みを待つ（`insert` は挿入だけ） */
const deliver = async ({ destination, inserted, input }: { destination: Exclude<VoiceDestination, { review: string }>; inserted: { value: string; caret: number }; input: VoiceFinishInput }): Promise<VoiceResult> => {
  if (input.finish === "insert") return resultOf({ kind: "inserted", body: inserted.value, patch: { caret: inserted.caret } });
  let count: number | null;
  try {
    const added = await addComment({ ...destination, body: inserted.value });
    count = (added.data as { count?: number }).count ?? null;
  } catch {
    // 溜められなかった: 挿入した中身を入力欄に残す
    return resultOf({ kind: "failed", body: inserted.value, patch: { detail: VOICE_TEXT.addFailed } });
  }
  await input.refreshComments();
  return resultOf({ kind: "added", body: "", patch: { count } });
};

/** 挿入した全文で、修正の入力の書き込みを「修正」と同じく修正する（`insert` は挿入だけ） */
const deliverEdit = async ({ destination, inserted, finish }: { destination: Extract<VoiceDestination, { review: string }>; inserted: { value: string; caret: number }; finish: VoiceFinish }): Promise<VoiceResult> => {
  if (finish === "insert") return resultOf({ kind: "inserted", body: inserted.value, patch: { caret: inserted.caret } });
  try {
    await updateComment(destination.review, { body: inserted.value });
    return resultOf({ kind: "edited", body: inserted.value });
  } catch (error) {
    // 修正できなかった: 挿入した中身と位置を入力欄に残す
    return resultOf({ kind: "failed", body: inserted.value, patch: { caret: inserted.caret, detail: error instanceof AppError ? error.message : VOICE_TEXT.editFailed } });
  }
};

/** 失敗した段階（入力欄が画面に無い間の通知の文を選ぶ） */
type VoiceStage = "transcribe" | "edit" | "add";

/** 録った音声を文字起こしして挿入し、押した終え方でレビュー中に溜めるか修正する */
const transcribeAndDeliver = async ({ audio, destination, input, alive }: { audio: Blob; destination: VoiceDestination; input: VoiceFinishInput; alive: () => boolean }): Promise<{ result: VoiceResult; stage: VoiceStage }> => {
  let text: string;
  try {
    const response = await postTranscription(audio, { headers: { "Content-Type": audio.type } });
    text = (response.data as { text: string }).text;
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 503) {
      const reason = (error.body as { reason?: "stopped" | "unsupported" } | null)?.reason ?? "stopped";
      return { result: resultOf({ kind: "unavailable", body: input.body, patch: { reason, detail: error.message } }), stage: "transcribe" };
    }
    return { result: resultOf({ kind: "failed", body: input.body, patch: { detail: error instanceof AppError ? error.message : VOICE_TEXT.failed } }), stage: "transcribe" };
  }
  // 文字起こしの間に録音を捨てた（行き先が削除された）: 何もしない
  if (!alive()) return { result: resultOf({ kind: "discarded", body: input.body }), stage: "transcribe" };
  // 話し声が無かった: 挿入もレビュー中への追加もしない
  if (text.trim() === "") return { result: resultOf({ kind: "failed", body: input.body, patch: { detail: VOICE_TEXT.failed } }), stage: "transcribe" };
  const inserted = insertAtCursor({ value: input.body, start: input.start, end: input.end, text });
  if (isReview(destination)) return { result: await deliverEdit({ destination, inserted, finish: input.finish }), stage: "edit" };
  return { result: await deliver({ destination, inserted, input }), stage: "add" };
};

/** 入力欄が画面に無い間に失敗したときの通知の文 */
const awayText = ({ stage, label }: { stage: VoiceStage; label: string }): string =>
  stage === "add" ? VOICE_TEXT.awayAddFailed(label) : stage === "edit" ? VOICE_TEXT.awayEditFailed(label) : VOICE_TEXT.awayTranscribeFailed(label);

/** 文字起こしを返したか（文字起こしの段階で失敗・使用できない・捨てたのでない） */
const transcribed = ({ result, stage }: { result: VoiceResult; stage: VoiceStage }): boolean => stage !== "transcribe" || (result.kind !== "failed" && result.kind !== "unavailable" && result.kind !== "discarded");

/** 録った音声（録音中・一時停止中は止めた録音、残っている録音は端末に残した断片をつないだ音声）。録れない状態なら null */
const takeAudio = (session: VoiceSession): Promise<Blob> | null => {
  if (session.phase === "restored" && session.restored !== null) return loadPersistedAudio({ recording: session.restored.recording });
  if (session.phase === "stalled") return session.stalledAudio === null ? null : Promise.resolve(session.stalledAudio);
  const current = recording;
  if ((session.phase !== "recording" && session.phase !== "paused") || current === null) return null;
  recording = null;
  return current.stop();
};

/** 文字起こしを終える。入力欄が画面に無い間に終わったら下書きへ適用し、失敗だけを通知する。文字起こしを返したら端末の録音を削除し、残っている録音の文字起こしに失敗したら残す */
export const finishVoice = async (input: VoiceFinishInput): Promise<VoiceResult> => {
  const { session } = useVoiceStore.getState();
  const taking = session === null ? null : takeAudio(session);
  if (session === null || taking === null) return resultOf({ kind: "failed", body: input.body, patch: { detail: VOICE_TEXT.failed } });
  logReload({ event: "finish_start", detail: { from: session.phase, mounted: input.mounted(), restored: session.restored !== null } });
  stopTimer();
  disarmStall();
  unlock();
  const stalled = session.phase === "stalled";
  useVoiceStore.setState((state) => ({ session: { ...session, phase: "transcribing", finishing: input.finish }, notice: stalled && state.notice?.kind === "stalled" ? null : state.notice }));
  const audio = await taking;
  const alive = (): boolean => useVoiceStore.getState().session?.ticket === session.ticket;
  const outcome = await transcribeAndDeliver({ audio, destination: session.destination, input, alive });
  // 溜める・修正する間に録音を捨てた: 下書きも通知も適用しない
  if (!alive()) {
    logReload({ event: "finish_end", detail: { kind: "discarded", mounted: input.mounted(), alive: false } });
    return resultOf({ kind: "discarded", body: input.body });
  }
  const { result, stage } = outcome;
  const kept = !transcribed(outcome);
  const keepRestored = session.restored !== null && kept;
  if (keepRestored) useVoiceStore.setState({ session: { ...session, phase: "restored" } });
  else if (stalled && kept) {
    // 途切れるまでの音声を文字起こしできなかった: 録音と通知を残し、取り直せるようにする
    useVoiceStore.setState({ session, notice: { kind: "stalled", text: VOICE_TEXT.stalled({ label: session.label, elapsed: formatElapsed(session.elapsed) }), key: session.key } });
  } else {
    // 文字起こしできなかった録音は端末に残し、読み込み直した後に戻せるようにする（このタブが閉じるまでロックを持つ）
    if (session.restored === null && kept) persist = null;
    else if (session.restored === null) dropPersist();
    else dropRestored(session.restored);
    useVoiceStore.setState({ session: null });
  }
  const finished = await settle({ session, input, result, stage });
  if (session.restored !== null && !keepRestored) restoreNext();
  logReload({ event: "finish_end", detail: { kind: finished.kind, mounted: input.mounted(), alive: true } });
  return finished;
};

/** 入力欄が画面に無い間に終わった結果を下書きへ適用し、失敗だけを通知する */
const settle = async ({ session, input, result, stage }: { session: VoiceSession; input: VoiceFinishInput; result: VoiceResult; stage: VoiceStage }): Promise<VoiceResult> => {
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
    notice: result.kind === "failed" || result.kind === "unavailable" ? { kind: "failed", text: awayText({ stage, label: session.label }), key: session.key } : state.notice,
  }));
  return result;
};

/** 向けた先の ID（通知に出す） */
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
  for (const id of Object.keys(useVoiceStore.getState().reviewBodies)) {
    if (!exists({ review: id, thread: null, target: null })) dropReviewBody(id);
  }
  const { session } = useVoiceStore.getState();
  if (session === null || exists(session.destination)) return;
  // 残っている録音は捨てずに、行き先が無い録音として残す
  if (session.restored !== null) {
    if (session.phase === "restored" && !session.restored.orphan) {
      markOrphan({ session, restored: session.restored });
      logReload({ event: "voice_discard", detail: { caller: "discard_voice", outcome: "orphaned" } });
    }
    return;
  }
  abandon();
  useVoiceStore.setState({ notice: { kind: "discarded", text: VOICE_TEXT.discarded(destinationId(session.destination)), key: null } });
  logReload({ event: "voice_discard", detail: { caller: "discard_voice", outcome: "abandoned" } });
};

/** 削除・送信した書き込みの修正の入力の録音と結果を、再読み込みを待たずに捨てる（録音・文字起こし中なら通知する） */
export const discardReviewVoice = (ids: readonly string[]): void => {
  dropReviewResults((destination) => ids.includes(destination.review));
  ids.forEach(dropReviewBody);
  const { session } = useVoiceStore.getState();
  if (session === null || !isReview(session.destination) || !ids.includes(session.destination.review)) return;
  abandon();
  useVoiceStore.setState({ notice: { kind: "discarded", text: VOICE_TEXT.discarded(session.destination.review), key: null } });
  logReload({ event: "voice_discard", detail: { caller: "discard_review_voice", outcome: "abandoned" } });
};

/** 開く画面が同じか、どちらも詳細（詳細パネルと詳細の全画面は、同じ行の修正の入力を行き来する）か */
export const isSameVoiceScreen = ({ a, b }: { a: VoiceView; b: VoiceView }): boolean => {
  const isDetail = (view: VoiceView): boolean => view === "panel" || view === "full";
  return a === b || (isDetail(a) && isDetail(b));
};

/** 録音していた書き込みへの切り替えで閉じる修正の入力の文字を残す（同じ書き込みは上書きする） */
export const keepReviewBody = ({ id, body }: { id: string; body: string }): void => {
  useVoiceStore.setState((state) => ({ reviewBodies: { ...state.reviewBodies, [id]: body } }));
};

/** 残した修正の入力の文字を破棄する */
export const dropReviewBody = (id: string): void => {
  useVoiceStore.setState((state) => (id in state.reviewBodies ? { reviewBodies: Object.fromEntries(Object.entries(state.reviewBodies).filter(([kept]) => kept !== id)) } : state));
};

/** 書き込みの修正の入力を開くときに入れる文字（画面に無い間に終わった結果・録音を始めたときの文字・残した文字の順。無ければ null） */
export const reviewBodyOf = (id: string): string | null => {
  const { session, results, reviewBodies } = useVoiceStore.getState();
  const result = Object.entries(results).find(([key]) => {
    const destination = targets.get(key)?.destination;
    return destination !== undefined && isReview(destination) && destination.review === id;
  });
  if (result !== undefined) return result[1].body;
  if (session !== null && isReview(session.destination) && session.destination.review === id && session.body !== null) return session.body;
  return reviewBodies[id] ?? null;
};

/** 録音の向けた先がその書き込みの修正なら、録音が持つ入力欄の文字を合わせる */
export const syncVoiceBody = ({ id, body }: { id: string; body: string }): void => {
  const { session } = useVoiceStore.getState();
  if (session === null || !isReview(session.destination) || session.destination.review !== id) return;
  useVoiceStore.setState({ session: { ...session, body } });
};

/** 録音していた入力欄の向けた先と開く画面を返却する（録音を始めていない入力欄は null）。通知せず、状態を変えない */
export const voiceInputOf = (key: string): Pick<VoiceInput, "destination" | "view"> | null => targets.get(key) ?? null;

/** 録音していた入力欄を開く要求を購読へ通知し、向けた先と開く画面を返却する（録音を始めていない入力欄は通知せずに null）。画面を移る前に呼ぶ */
export const openVoice = (key: string): Pick<VoiceInput, "destination" | "view"> | null => {
  const target = voiceInputOf(key);
  if (target === null) return null;
  useVoiceStore.setState({ opening: { ...target } });
  return target;
};

/** 録音していた入力欄を開く要求を受けるたびに呼ぶ関数を登録し、やめる関数を返却する */
export const onVoiceOpen = (listener: (target: Pick<VoiceInput, "destination" | "view">) => void): (() => void) =>
  useVoiceStore.subscribe((state, previous) => {
    if (state.opening !== null && state.opening !== previous.opening) listener(state.opening);
  });

/** 画面で録音中か、結果を待っている修正の入力の書き込みの ID（無ければ null） */
export const voiceEditingOf = (view: VoiceView): string | null => {
  const { session, results } = useVoiceStore.getState();
  if (session !== null && isSameVoiceScreen({ a: session.view, b: view }) && isReview(session.destination)) return session.destination.review;
  for (const key of Object.keys(results)) {
    const target = targets.get(key);
    if (target !== undefined && isSameVoiceScreen({ a: target.view, b: view }) && isReview(target.destination)) return target.destination.review;
  }
  return null;
};

/** 通知を閉じる。行き先が無い録音の文字起こしの結果を閉じたら、次の戻す対象を取る */
export const dismissVoiceNotice = (): void => {
  const closed = useVoiceStore.getState().notice;
  useVoiceStore.setState({ notice: null });
  if (closed?.kind === "orphan-result") restoreNext();
};

/** 行き先が無い録音にして通知する */
const markOrphan = ({ session, restored }: { session: VoiceSession; restored: RestoredVoice }): void => {
  const id = destinationId(session.destination);
  useVoiceStore.setState({
    session: { ...session, restored: { ...restored, orphan: true } },
    notice: { kind: "orphan", text: VOICE_TEXT.orphan({ id, elapsed: formatElapsed(session.elapsed) }), key: null },
  });
};

/** 記録を取得し終えた後に呼ぶ。session が無いときだけ、開いたワークスペースの残っている録音の先頭を戻し、残りのロックを解く */
export const restoreVoice = async ({ workspace, exists }: { workspace: string; exists: (destination: VoiceDestination) => boolean }): Promise<void> => {
  restoreContext = { workspace, exists };
  if (useVoiceStore.getState().session !== null || starting) return;
  const listed = await listPersisted({ workspace });
  const [first, ...rest] = useVoiceStore.getState().session === null ? listed : [];
  const orphan = first !== undefined && (isOutdatedRuleRecording(first.recording) || !exists(first.recording.destination));
  logReload({ event: "restore_check", detail: { count: listed.length, orphan: first === undefined ? null : orphan } });
  for (const other of useVoiceStore.getState().session === null ? rest : listed) other.release();
  if (first === undefined) return;
  const { recording: kept } = first;
  lastTicket += 1;
  targets.set(kept.key, { destination: kept.destination, view: kept.view });
  const session: VoiceSession = {
    key: kept.key,
    destination: kept.destination,
    view: kept.view,
    label: kept.label,
    body: null,
    selection: kept.selection,
    phase: "restored",
    finishing: null,
    elapsed: kept.elapsed,
    levels: [],
    ticket: lastTicket,
    restored: { recording: kept, release: first.release, orphan: false },
    stalledAudio: null,
  };
  if (orphan) {
    markOrphan({ session, restored: { recording: kept, release: first.release, orphan: false } });
    return;
  }
  useVoiceStore.setState({ session, notice: { kind: "restorable", text: VOICE_TEXT.restorable({ label: kept.label, elapsed: formatElapsed(kept.elapsed) }), key: kept.key } });
};

/** トップバーの「入力欄を開く」で、残っている録音の通知だけを削除する（入力欄は session で残っている録音を出す） */
export const openRestoredVoice = (): void => {
  useVoiceStore.setState({ notice: null });
  logReload({ event: "restore_open" });
};

/** 行き先が無い録音を文字起こしし、結果を通知に出して録音を削除する（送信しない）。失敗したら録音を残す */
export const transcribeOrphanVoice = async (): Promise<void> => {
  const { session } = useVoiceStore.getState();
  if (session?.phase !== "restored" || session.restored === null) return;
  const { restored } = session;
  const id = destinationId(session.destination);
  const elapsed = formatElapsed(session.elapsed);
  useVoiceStore.setState({ notice: { kind: "orphan-transcribing", text: VOICE_TEXT.orphanTranscribing({ id, elapsed }), key: null } });
  let text = "";
  try {
    const audio = await loadPersistedAudio({ recording: restored.recording });
    const response = await postTranscription(audio, { headers: { "Content-Type": audio.type } });
    text = (response.data as { text: string }).text;
  } catch {
    // 文字起こしできなかった: 録音を残して、もう一度文字起こしするか破棄できるようにする
  }
  logReload({ event: "orphan_transcribe_end", detail: { transcribed: text.trim() !== "" } });
  if (useVoiceStore.getState().session?.ticket !== session.ticket) return;
  if (text.trim() === "") {
    useVoiceStore.setState({ notice: { kind: "orphan-failed", text: VOICE_TEXT.orphanFailed(elapsed), key: null } });
    return;
  }
  dropRestored(restored);
  useVoiceStore.setState({ session: null, notice: { kind: "orphan-result", text: VOICE_TEXT.orphanResult, key: null, result: text } });
};

/** 入力欄が画面に無い間の結果を受け取って削除する */
export const takeVoiceResult = (key: string): VoiceResult | null => {
  const result = useVoiceStore.getState().results[key];
  if (result === undefined) return null;
  useVoiceStore.setState((state) => ({ results: Object.fromEntries(Object.entries(state.results).filter(([name]) => name !== key)) }));
  return result;
};

/** 読み込み直しの記録に付ける、今の音声入力の段階と録音の ID */
export const voiceLogContext = (): ReloadLogContext => {
  const { session } = useVoiceStore.getState();
  if (session === null) return { phase: null, recordingId: null };
  const phases = { recording: "recording", paused: "paused", stalled: "paused", transcribing: "transcribing", restored: null } as const satisfies Record<VoiceSession["phase"], ReloadLogContext["phase"]>;
  return { phase: phases[session.phase], recordingId: persist?.id ?? session.restored?.recording.id ?? null };
};

/** 状態が変わるたびに呼ぶ関数を登録し、やめる関数を返却する（React の外から購読する） */
export const subscribeVoice = (listener: () => void): (() => void) => useVoiceStore.subscribe(listener);

/** 今の状態（テストと React の外から読み込む） */
export const readVoiceState = (): VoiceState => useVoiceStore.getState();

/** 録音を捨てて初めの状態に戻す（テスト） */
export const resetVoiceStore = (): void => {
  abandon();
  starting = false;
  restoreContext = null;
  targets.clear();
  useVoiceStore.setState({ session: null, notice: null, results: {}, reviewBodies: {}, opening: null });
};
