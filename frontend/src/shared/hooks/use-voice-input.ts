// 文字起こしの可否の query と、画面で 1 つの音声入力のうち入力欄の分をまとめて、部品へ引き渡す音声入力の props を返却する
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { getGetTranscriptionQueryOptions } from "@/shared/api/generated/preview";
import type { TranscriptionStatus } from "@/shared/api/generated/model";
import { micSupported, VOICE_TEXT, type VoiceFinish } from "@/shared/core/voice";
import { commentsQuery } from "@/shared/hooks/preview-queries";
import { useLatest } from "@/shared/hooks/use-latest";
import { cancelVoice, finishVoice, pauseVoice, resumeVoice, startVoice, takeVoiceResult, useVoiceSessionFor, type VoiceDestination, type VoiceResult, type VoiceView } from "@/shared/stores/voice-store";

/** 音声入力の状態（部品設計の `voice`） */
type VoicePhase = "idle" | "disabled" | "recording" | "paused" | "transcribing" | "restored";

/** 音声入力の結果（部品の `status` に重ねる） */
export type VoiceStatus = "idle" | "inserted" | "voice-failed";

type VoiceInputOptions = {
  /** 入力欄の識別（`{target}#{loc}` か `thread:{id}` か `new-thread`） */
  key: string;
  destination: VoiceDestination;
  /** 入力欄を開く画面 */
  view: VoiceView;
  /** トップバーに出す入力欄の名前 */
  label: string;
  /** 入力欄の中身 */
  body: string;
  /** 入力欄の中身を書き換える */
  onBodyChange: (body: string) => void;
  /** 録音を終えるボタンを押したときのカーソルの位置 */
  getSelection: () => { start: number; end: number };
  /** 修正の入力で、文字起こしの結果で書き込みを修正できたとき（使う側が修正の入力を閉じ、その行の「修正」のボタンへフォーカスを移す） */
  onEdited?: () => void;
  /** 文字起こしの結果をレビュー中に溜めたとき（使う側が入力を空にし、溜めた結果とフォーカスをキーボードで溜めたときと同じく扱う）。`away` は入力欄が画面に無い間に溜めたか */
  onAdded?: (result: { count: number | null; away: boolean }) => void;
};

/** 文字起こしの可否の query のキー */
const transcriptionKey = () => getGetTranscriptionQueryOptions().queryKey;

/** 文字起こしの可否。マイクのボタンを描く画面と設定の画面が開いたときに読み込む（書き換えの通知では再読み込みしない） */
export const useTranscriptionStatus = () =>
  useQuery({
    ...getGetTranscriptionQueryOptions(),
    staleTime: Number.POSITIVE_INFINITY,
    select: (response) => (response.status === 200 ? response.data : null),
  });

/** 503 の結果から、使用できない旨の可否を組む（知っているプリセットは残す） */
const unavailableStatus = ({ result, known }: { result: VoiceResult; known: TranscriptionStatus | null }): TranscriptionStatus => ({
  presets: [],
  preset: known?.preset ?? null,
  available: false,
  reason: result.reason ?? "stopped",
  detail: result.detail,
});

/** マイクのボタンを押せない理由（押せるなら null） */
const blockedReasonOf = ({ availability, session }: { availability: TranscriptionStatus | null; session: ReturnType<typeof useVoiceSessionFor> }): string | null => {
  if (!micSupported()) return VOICE_TEXT.noMicrophone;
  if (availability !== null && !availability.available) return availability.detail;
  if (session === "busy") return VOICE_TEXT.busy;
  if (session === "restored-busy") return VOICE_TEXT.restoredBusy;
  return null;
};

type LocalResult = { key: string; status: VoiceStatus; detail: string | null };

export const useVoiceInput = ({ key, destination, view, label, body, onBodyChange, getSelection, onEdited, onAdded }: VoiceInputOptions) => {
  const queryClient = useQueryClient();
  const status = useTranscriptionStatus();
  const session = useVoiceSessionFor(key);
  const [result, setResult] = useState<LocalResult>({ key, status: "idle", detail: null });
  // 画面に出ている入力欄の識別（削除されたら null）。文字起こしを待つ間に削除されたかを確認する
  const shownKey = useRef<string | null>(null);

  /** 文字起こしを終えた結果を入力欄と `status` に適用する */
  const apply = useCallback(
    ({ owner, done, away }: { owner: string; done: VoiceResult; away: boolean }): void => {
      const show = (next: Omit<LocalResult, "key">): void => {
        setResult({ key: owner, ...next });
      };
      switch (done.kind) {
        case "added":
          show({ status: "idle", detail: null });
          onAdded?.({ count: done.count, away });
          return;
        case "inserted":
          onBodyChange(done.body);
          show({ status: "inserted", detail: null });
          return;
        case "edited":
          onBodyChange(done.body);
          show({ status: "idle", detail: null });
          void queryClient.invalidateQueries({ queryKey: commentsQuery().queryKey });
          onEdited?.();
          return;
        case "failed":
          onBodyChange(done.body);
          show({ status: "voice-failed", detail: done.detail });
          return;
        case "discarded":
          // 文字起こし中に録音を捨てた: 入力欄はそのまま
          return;
        case "unavailable":
          // サービスが使用できない: 可否を書き換えてマイクのボタンを押せなくする
          queryClient.setQueryData(transcriptionKey(), { status: 200, data: unavailableStatus({ result: done, known: status.data ?? null }), headers: new Headers() });
          show({ status: "voice-failed", detail: done.detail });
          return;
        default: {
          const never: never = done.kind;
          return never;
        }
      }
    },
    [onAdded, onBodyChange, onEdited, queryClient, status.data],
  );

  // 入力欄が付いたとき、画面に無い間に終わった結果を受け取る
  const applyRef = useLatest(apply);
  useEffect(() => {
    shownKey.current = key;
    const away = takeVoiceResult(key);
    if (away !== null) applyRef.current({ owner: key, done: away, away: true });
    return () => {
      shownKey.current = null;
    };
  }, [applyRef, key]);

  const mine = session !== null && session !== "busy" && session !== "restored-busy" ? session : null;
  const blockedReason = blockedReasonOf({ availability: status.data ?? null, session });
  // 行き先が無い残っている録音は、入力欄から扱わない（トップバーの帯で扱う）
  const phase = mine?.phase === "stalled" ? "restored" : mine?.phase;
  const voice: VoicePhase = blockedReason !== null || mine?.restored?.orphan === true ? "disabled" : (phase ?? "idle");

  const onVoiceStart = useCallback(async (): Promise<void> => {
    setResult({ key, status: "idle", detail: null });
    const failure = await startVoice({ key, destination, view, label, body, selection: getSelection() });
    if (failure !== null) setResult({ key, status: "voice-failed", detail: failure === "denied" ? VOICE_TEXT.denied : VOICE_TEXT.noMicrophone });
  }, [body, destination, getSelection, key, label, view]);

  const onVoiceCancel = useCallback(() => {
    if (mine !== null) cancelVoice();
  }, [mine]);

  const onVoicePause = useCallback(() => {
    if (mine?.phase === "recording") pauseVoice();
  }, [mine]);

  const onVoiceResume = useCallback(() => {
    if (mine?.phase === "paused") resumeVoice();
  }, [mine]);

  /** 音声入力の結果を削除する（入力を始めたときと、録音を終えるとき） */
  const clearResult = useCallback(() => {
    setResult((current) => (current.status === "idle" ? current : { key, status: "idle", detail: null }));
  }, [key]);

  const onVoiceDone = useCallback(async (finish: VoiceFinish): Promise<void> => {
    if (mine?.phase !== "recording" && mine?.phase !== "paused" && mine?.phase !== "restored" && mine?.phase !== "stalled") return;
    // 録音中と一時停止中は入力欄の中身を変えられないため、マイクを押したときの範囲へ挿入する（描き直した入力欄のカーソルの位置は参照しない）
    const { start, end } = mine.phase === "recording" || mine.phase === "paused" ? mine.selection : getSelection();
    // 前の失敗を、これから終える録音の結果として扱わない
    clearResult();
    const done = await finishVoice({ body, start, end, finish, mounted: () => shownKey.current === key, refreshComments: () => queryClient.invalidateQueries({ queryKey: commentsQuery().queryKey }) });
    if (shownKey.current === key) apply({ owner: key, done, away: false });
    // 画面に無い間に修正できた: レビュー中の書き込みを読み直すだけにする
    else if (done.kind === "edited") void queryClient.invalidateQueries({ queryKey: commentsQuery().queryKey });
  }, [apply, body, clearResult, getSelection, key, mine, queryClient]);

  const onVoiceBlocked = useCallback(() => {
    setResult({ key, status: "voice-failed", detail: blockedReason });
    // マイクを使用できるページなら、サービスが使用できるようになったかを再読み込みする（録音は始めない）
    if (micSupported()) void queryClient.invalidateQueries({ queryKey: transcriptionKey() });
  }, [blockedReason, key, queryClient]);

  const shown = result.key === key ? result : null;
  return {
    voice,
    voiceReason: blockedReason,
    elapsed: mine?.elapsed ?? 0,
    levels: mine?.phase === "recording" || mine?.phase === "paused" ? mine.levels : [],
    finishing: mine?.finishing ?? undefined,
    status: shown?.status ?? "idle",
    detail: shown?.detail ?? null,
    onVoiceStart,
    onVoiceCancel,
    onVoicePause,
    onVoiceResume,
    onVoiceDone,
    onVoiceBlocked,
    clearResult,
  };
};
