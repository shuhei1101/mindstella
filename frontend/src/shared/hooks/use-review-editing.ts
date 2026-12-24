// レビュー中の書き込みの修正の入力で、書き換えている 1 行の状態と、録音していた書き込みへの切り替えを持つ
import { useEffect, useRef, useState } from "react";

import type { ReviewItem } from "@/shared/core/comments";
import { dropReviewBody, isSameVoiceScreen, keepReviewBody, onVoiceOpen, reviewBodyOf, syncVoiceBody, voiceEditingOf, type VoiceView } from "@/shared/stores/voice-store";

/** 書き換えている行（`body` は入力している文字、`error` は修正できなかった理由） */
type Editing = { id: string; body: string; error: string | null };

type ReviewEditing = {
  /** 書き換えている行（無ければ null） */
  editing: Editing | null;
  /** 行を開く。前の行は閉じる */
  startEditing: (id: string) => void;
  /** 入力している文字を書き換える */
  changeBody: (body: string) => void;
  /** 修正できなかった理由を、入力している文字とともに出す */
  failEditing: (failed: { id: string; body: string; error: string }) => void;
  /** 書き換えている行を閉じる */
  stopEditing: () => void;
};

/** 書き換えている行と操作を返却する。録音していた入力欄を開く要求を受けると、録音していた書き込みへ切り替える */
export const useReviewEditing = ({ view, items }: { view: VoiceView; items: readonly ReviewItem[] }): ReviewEditing => {
  /** 残した文字か、保存済みの本文を入れた行（画面に無い書き込みは null） */
  const rowOf = (id: string): Editing | null => {
    const item = items.find((one) => one.id === id);
    return item === undefined ? null : { id, body: reviewBodyOf(id) ?? item.body ?? "", error: null };
  };
  // 録音中か結果待ちの修正の入力があれば、その行を書き換えている状態で開く
  const [editing, setEditing] = useState<Editing | null>(() => {
    const voiced = voiceEditingOf(view);
    return voiced === null ? null : rowOf(voiced);
  });

  const startEditing = (id: string): void => {
    setEditing(rowOf(id));
    // 残していた文字は、入力欄へ入れた時点で破棄する
    dropReviewBody(id);
  };

  /** 録音していた入力欄を開く要求を受ける */
  const switchTo = ({ destination, view: opened }: Parameters<Parameters<typeof onVoiceOpen>[0]>[0]): void => {
    if (!("review" in destination) || editing?.id === destination.review) return;
    // 切り替えで閉じる行の文字を残す
    if (editing !== null) keepReviewBody({ id: editing.id, body: editing.body });
    if (isSameVoiceScreen({ a: view, b: opened }) && items.some((one) => one.id === destination.review)) startEditing(destination.review);
    else setEditing(null);
  };
  const latest = useRef(switchTo);
  useEffect(() => {
    latest.current = switchTo;
  });
  useEffect(() => onVoiceOpen((target) => { latest.current(target); }), []);

  return {
    editing,
    startEditing,
    changeBody: (body) => {
      setEditing((current) => (current === null ? current : { ...current, body }));
      // 途切れた録音・残っている録音の入力欄は書き換えられるため、録音の状態が持つ文字も合わせる
      if (editing !== null) syncVoiceBody({ id: editing.id, body });
    },
    failEditing: setEditing,
    stopEditing: () => {
      setEditing(null);
    },
  };
};
