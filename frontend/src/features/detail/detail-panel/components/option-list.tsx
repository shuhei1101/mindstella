// 検討事項の案のカード（左上の記号のアイコン、採用 / 不採用と推奨のバッジ、右上の「選択」のトグル。選んだ案は枠線で示す。採用した案が無いときは推奨の案の理由を「推奨理由」の欄に出す）。差分の表示の間は前の値と今の値を並べ、「選択」のトグルも出す
import { Button, VisuallyHidden } from "@mantine/core";
import type { ReactNode } from "react";

import { KeyDiff } from "@/features/detail/detail-panel/components/key-diff";
import { ValueText } from "@/features/detail/detail-panel/components/value-text";
import { Icon } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";
import type { Option } from "@/shared/core/records";

import classes from "./option-list.module.css";

type Field = "pros" | "cons" | "note" | "reason";

const FIELDS: [string, Field][] = [
  ["メリット", "pros"],
  ["デメリット", "cons"],
  ["備考", "note"],
  ["理由", "reason"],
];

const optionText = (value: string | string[] | undefined): string | undefined => {
  if (Array.isArray(value)) return value.length === 0 ? undefined : value.join("、");
  return value;
};

/** 案の採用の結果の文字。「不採用」は、検討事項が決定済みのときだけにする */
const resultOf = ({ option, decided }: { option: Option | undefined; decided: boolean }): string | null => {
  if (option?.adopted === true) return "採用";
  return option?.adopted === false && decided ? "不採用" : null;
};

/** 案の記号の丸いアイコン */

/** 推奨・採用・不採用のバッジ */

/** 利用者が選んだ案（送信前のレビュー中。AI の採用とは別） */
export type OptionChoice = { key: string; sent?: boolean };

type OptionListProps = {
  options: readonly Option[];
  previous: readonly Option[] | null;
  /** 並べる案の検討事項が決定済みか（差分の表示の間は、今の値のバージョンの状態で決める）。省くと「不採用」を出さない */
  decided?: boolean;
  /** 差分の表示の前の値のバージョンで、検討事項が決定済みか */
  previousDecided?: boolean;
  marks?: Record<string, ReactNode>;
  /** 利用者が選んだ案。`onChoose` を引き渡したときだけ使用する */
  choice?: OptionChoice | null;
  /** 案を選んだとき。引き渡したときだけ、未決定の検討事項の案のカードに選ぶ操作を出す */
  onChoose?: (choice: OptionChoice) => void;
  /** 選んだ案を取り消したとき */
  onCancelChoice?: () => void;
  /** 選べる案の記号。差分の表示の間に、今の案に無い記号のカードへ「選択」を出さないために渡す。省くと全てのカードで選べる */
  choosableKeys?: ReadonlySet<string>;
};

/** 案を選ぶトグルのボタン。押すと選び、選んでいる案をもう一度押すと取り消す（送信済みの選択は取り消せない） */
const ChooseToggle = ({ optionKey, chosen, sent, onChoose, onCancel }: { optionKey: string; chosen: boolean; sent: boolean; onChoose: (choice: OptionChoice) => void; onCancel: (() => void) | undefined }) => (
  <Button
    variant={chosen ? "filled" : "default"}
    aria-pressed={chosen}
    aria-label={chosen ? `案 ${optionKey} を選んでいます${sent ? "（送信済み）" : "（未送信）"}` : `案 ${optionKey} を選ぶ`}
    title={chosen ? (sent ? "送信済みの選択" : "選択を取り消す") : "この案を選ぶ"}
    disabled={chosen && sent}
    className={classes.choose}
    onClick={() => {
      if (chosen) onCancel?.();
      else onChoose({ key: optionKey });
    }}
  >
    <Icon name="check" className={classes.icon} />
    選択
  </Button>
);

/** 案のカードに引き渡す、選ぶ操作の状態 */
type ChooseState = { chosen: boolean; sent: boolean; onChoose: (choice: OptionChoice) => void; onCancel: (() => void) | undefined };

/** 案のカード 1 枚 */
const OptionCard = ({ option, before, compare, hasAdopted, decided, previousDecided, mark, choose }: { option: Option; before: Option | undefined; compare: boolean; hasAdopted: boolean; decided: boolean; previousDecided: boolean; mark: ReactNode; choose?: ChooseState }) => {
  const recommended = option.recommended === true && !hasAdopted;
  const rows = FIELDS.map(([label, field]) => ({ label: recommended && field === "reason" ? "推奨理由" : label, field, value: optionText(option[field]), was: optionText(before?.[field]) }))
    .filter(({ value, was }) => (value !== undefined && value !== "") || (compare && was !== undefined));
  const chosen = choose?.chosen === true;
  const sent = chosen && choose?.sent === true;
  return (
    <div data-chosen={chosen ? "" : undefined} data-sent={sent || undefined} data-adopted={option.adopted === true || undefined} className={classes.card}>
      <div className={classes.cardHead}>
        <span className={classes.key}>
          <VisuallyHidden>案 </VisuallyHidden>
          {option.key}
        </span>
        <div data-key={`options[${option.key}].content`} className={classes.content}>
          {compare && before?.content !== option.content ? <KeyDiff was={before?.content ?? null} now={option.content} /> : <ValueText value={option.content} commentKey={`options[${option.key}].content`} />}
        </div>
        {recommended ? (
          <OutlineBadge label="推奨" icon="star" className={classes.badge} dataAttributes={{ "data-tone": "adopted" }} />
        ) : null}
        <ResultBadge before={before} option={option} compare={compare} decided={decided} previousDecided={previousDecided} />
        {choose === undefined ? null : <ChooseToggle optionKey={option.key} chosen={chosen} sent={sent} onChoose={choose.onChoose} onCancel={choose.onCancel} />}
        {mark}
      </div>
      {rows.length > 0 ? (
        <dl className={classes.list}>
          {rows.map(({ label, field, value, was }) => (
            <div key={field} className={classes.field}>
              <dt className={classes.term}>{label}</dt>
              <dd data-key={`options[${option.key}].${field}`}>{compare && was !== value ? <KeyDiff was={was ?? null} now={value ?? null} /> : <ValueText value={value} commentKey={`options[${option.key}].${field}`} />}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
};

/** 採用・不採用のバッジ（差分の表示の間は前の値と今の値） */
const ResultBadge = ({ before, option, compare, decided, previousDecided }: { before: Option | undefined; option: Option; compare: boolean; decided: boolean; previousDecided: boolean }) => {
  const result = resultOf({ option, decided });
  const previousResult = resultOf({ option: before, decided: previousDecided });
  if (compare && previousResult !== result) return <KeyDiff was={previousResult} now={result} plain />;
  if (result === null) return null;
  return <OutlineBadge label={result} className={classes.badge} dataAttributes={{ "data-tone": option.adopted === true ? "result" : "rejected" }} />;
};

export const OptionList = ({ options, previous, decided = false, previousDecided = false, marks = {}, choice = null, onChoose, onCancelChoice, choosableKeys }: OptionListProps) => {
  const compare = previous !== null;
  const removed = (previous ?? []).filter((entry) => !options.some((option) => option.key === entry.key));
  const hasAdopted = options.some((option) => option.adopted === true);
  // 選ぶ操作は onChoose を受けたときだけ出す（選べる状態かは使用する側が今の状態で決め、差分の表示の間も今の案にある記号のカードに出す）
  const choosable = (key: string): boolean => choosableKeys === undefined || choosableKeys.has(key);
  return (
    <div className={classes.moreRow}>
      {options.map((option) => (
        <OptionCard
          key={option.key}
          option={option}
          before={previous?.find((entry) => entry.key === option.key)}
          compare={compare}
          hasAdopted={hasAdopted}
          decided={decided}
          previousDecided={previousDecided}
          mark={marks[option.key]}
          {...(onChoose !== undefined && choosable(option.key) ? { choose: { chosen: choice?.key === option.key, sent: choice?.key === option.key && choice.sent === true, onChoose, onCancel: onCancelChoice } } : {})}
        />
      ))}
      {removed.map((option) => (
        <div key={option.key} className={classes.meta}>
          <span className={classes.metaText}>{option.key}</span>
          <del className="df-was">
            <VisuallyHidden>消した案: </VisuallyHidden>
            {option.content}
          </del>
        </div>
      ))}
    </div>
  );
};
