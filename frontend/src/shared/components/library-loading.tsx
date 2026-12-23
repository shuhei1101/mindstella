// 描画のライブラリを待つ間に、本文・表・ボードの位置へ出す読み込み中の表示。読み込みを始めてからの経過時間に応じて中身を替える
import { Loader } from "@mantine/core";
import { useEffect, useState } from "react";

import { PENDING_SPINNER_DELAY_MS } from "@/shared/components/pending-button";

import classes from "./library-loading.module.css";

/** 読み込みを始めてから、時間がかかっていることを伝える文言に替えるまでのミリ秒 */
const SLOW_DELAY_MS = 10_000;

/** 表示の段階。`waiting` は中身を出さない */
type Stage = "waiting" | "loading" | "slow";

/** 段階ごとの文言 */
const labelOf = ({ stage, target }: { stage: Exclude<Stage, "waiting">; target: string }): string =>
  stage === "loading" ? `${target}を読み込んでいます` : `${target}の読み込みに時間がかかっています`;

const stageOf = (elapsed: number): Stage => {
  if (elapsed >= SLOW_DELAY_MS) return "slow";
  return elapsed >= PENDING_SPINNER_DELAY_MS ? "loading" : "waiting";
};

type LibraryLoadingProps = {
  /** 待っているライブラリの読み込みを始めた時刻（`performance.now()` の値） */
  startedAt: number;
  /** 読み込んでいるものの名前 */
  target?: string;
};

export const LibraryLoading = ({ startedAt, target = "本文" }: LibraryLoadingProps) => {
  // 2 つのライブラリの片方が先に届いても数え直さないよう、配置した時点の値を使用し続ける
  const [origin] = useState(startedAt);
  const [stage, setStage] = useState<Stage>(() => stageOf(performance.now() - origin));
  useEffect(() => {
    if (stage === "slow") return undefined;
    const next = stage === "waiting" ? ({ stage: "loading", delay: PENDING_SPINNER_DELAY_MS } as const) : ({ stage: "slow", delay: SLOW_DELAY_MS } as const);
    const timer = window.setTimeout(() => { setStage(next.stage); }, origin + next.delay - performance.now());
    return () => { window.clearTimeout(timer); };
  }, [stage, origin]);
  // 中身を持った要素を追加すると読み上げない支援技術があるため、要素は中身が無い間も配置する
  return (
    <p role="status" data-library-loading className={classes.root}>
      {stage === "waiting" ? null : (
        <>
          <Loader size="xs" aria-hidden className={classes.loader} />
          {labelOf({ stage, target })}
        </>
      )}
    </p>
  );
};
