// 変わったキーの前の値と今の値を並べる。文字どうしは変わった単語に面を付ける
import { VisuallyHidden } from "@mantine/core";
import { createContext, useContext, type ReactNode } from "react";

import { useLibrary } from "@/shared/adapters/libraries";
import { diffInline, LINE_DIFF_TIMEOUT_MS, type InlinePart, type JsDiff } from "@/shared/core/diff";
import { NO_VALUE, toText } from "@/shared/core/format";
import type { Item } from "@/shared/core/records";

/** 差分に出さないキー */
const UNDIFFED_KEYS = new Set(["id", "created", "updated", "updated_by", "history", "history_dropped_seq", "body"]);

/** キーの値を差分に並べる文字にする。値が無ければ null */
export const valueText = (value: unknown): string | null => {
  if (value === undefined || value === null || value === "") return null;
  if (Array.isArray(value)) return value.length === 0 ? null : value.join("、");
  return toText(value);
};

/** 前のバージョンと後のバージョンで値が変わったキーの見分けと、前のバージョン */
export type KeyDiffs = { has: (key: string) => boolean; left: Record<string, unknown>; right: Record<string, unknown> };

export const keyDiffs = ({ before, after }: { before: Item; after: Item }): KeyDiffs => {
  const left: Record<string, unknown> = { ...before };
  const right: Record<string, unknown> = { ...after };
  const changed = new Set([...new Set([...Object.keys(left), ...Object.keys(right)])].filter((key) => !UNDIFFED_KEYS.has(key) && JSON.stringify(left[key]) !== JSON.stringify(right[key])));
  return { has: (key) => changed.has(key), left, right };
};

/** 1 回の描画で本文の差分と共有する、単語の差分を打ち切る時刻 */
export const DiffDeadlineContext = createContext(0);

/** 今から単語の差分に使用できる時間の後の時刻を返却する */
export const nextDiffDeadline = (): number => performance.now() + LINE_DIFF_TIMEOUT_MS;

const WORD_CLASS = { added: "df-word df-add", removed: "df-word df-del" };

const Words = ({ parts }: { parts: InlinePart[] }) => (
  <>
    {parts.map((part, position) =>
      part.kind === "same" ? (
        part.text
      ) : (
        <span key={`${String(position)}:${part.text}`} className={WORD_CLASS[part.kind]}>
          {part.text}
        </span>
      ),
    )}
  </>
);

type KeyDiffProps = { was: ReactNode; now: ReactNode; plain?: boolean };

export const KeyDiff = ({ was, now, plain = false }: KeyDiffProps) => {
  const { library } = useLibrary("jsdiff");
  const deadline = useContext(DiffDeadlineContext);
  const empty = (value: ReactNode): boolean => value === null || value === undefined || value === false || value === "";
  const inline = typeof was === "string" && typeof now === "string" && was !== "" && now !== "" && library !== null ? diffInline({ before: was, after: now, deadline, jsdiff: library as JsDiff }) : null;
  return (
    <span className={plain ? "df-kv df-plain" : "df-kv"}>
      <del className="df-was">
        <VisuallyHidden>前の値: </VisuallyHidden>
        {inline === null ? (empty(was) ? NO_VALUE : was) : <Words parts={inline.before} />}
      </del>
      <span className="df-arrow" aria-hidden="true">
        →
      </span>
      <ins className="df-now">
        <VisuallyHidden>今の値: </VisuallyHidden>
        {inline === null ? (empty(now) ? NO_VALUE : now) : <Words parts={inline.after} />}
      </ins>
    </span>
  );
};
