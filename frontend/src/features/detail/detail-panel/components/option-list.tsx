// 検討事項の案のカード（左上の記号のアイコン、採用 / 不採用と推奨のバッジ、右上の「選択」のトグル。選んだ案は枠線で示す。採用した案が無いときは推奨の案の理由を「推奨理由」の欄に出す）。差分の表示の間は前の値と今の値を並べ、「選択」のトグルも出す
import type { ReactNode } from "react";

import { KeyDiff } from "@/features/detail/detail-panel/components/key-diff";
import { ValueText } from "@/features/detail/detail-panel/components/value-text";
import { Icon } from "@/shared/components/icon";
import { Button } from "@/shared/components/ui/button";
import type { Option } from "@/shared/core/records";
import { cn } from "@/shared/lib/cn";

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

const resultOf = (option: Option | undefined): string | null => {
  if (option === undefined) return null;
  if (option.adopted === true) return "採用";
  return option.adopted === false ? "不採用" : null;
};

/** 案の記号の丸いアイコン */
const KEY_ICON_CLASS = "grid size-6 flex-none place-items-center rounded-full bg-muted font-mono text-small font-semibold text-foreground";

/** 推奨・採用・不採用のバッジ */
const BADGE_CLASS = "inline-flex h-6 flex-none items-center gap-0.5 rounded-control border px-1.5 text-xs";

/** 利用者が選んだ案（送信前のレビュー中。AI の採用とは別） */
export type OptionChoice = { key: string; sent?: boolean };

export type OptionListProps = {
  options: readonly Option[];
  previous: readonly Option[] | null;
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
    variant="outline"
    aria-pressed={chosen}
    aria-label={chosen ? `案 ${optionKey} を選んでいます${sent ? "（送信済み）" : "（未送信）"}` : `案 ${optionKey} を選ぶ`}
    title={chosen ? (sent ? "送信済みの選択" : "選択を取り消す") : "この案を選ぶ"}
    disabled={chosen && sent}
    className={cn("h-6 flex-none gap-0.5 px-1.5 text-xs font-normal", chosen && "border-primary bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-100")}
    onClick={() => {
      if (chosen) onCancel?.();
      else onChoose({ key: optionKey });
    }}
  >
    <Icon name="check" className="size-3" />
    選択
  </Button>
);

/** 案のカードに引き渡す、選ぶ操作の状態 */
type ChooseState = { chosen: boolean; sent: boolean; onChoose: (choice: OptionChoice) => void; onCancel: (() => void) | undefined };

/** 案のカード 1 枚 */
const OptionCard = ({ option, before, compare, decided, mark, choose }: { option: Option; before: Option | undefined; compare: boolean; decided: boolean; mark: ReactNode; choose?: ChooseState }) => {
  const recommended = option.recommended === true && !decided;
  const rows = FIELDS.map(([label, field]) => ({ label: recommended && field === "reason" ? "推奨理由" : label, field, value: optionText(option[field]), was: optionText(before?.[field]) }))
    .filter(({ value, was }) => (value !== undefined && value !== "") || (compare && was !== undefined));
  const chosen = choose?.chosen === true;
  const sent = chosen && choose?.sent === true;
  return (
    <div data-chosen={chosen ? "" : undefined} className={cn("rounded-control border border-border-soft p-2", option.adopted === true && "border-mark-line bg-mark-weak", chosen && "outline-2 outline-offset-1 outline-primary", chosen && !sent && "outline-dashed")}>
      <div className="flex items-start gap-2">
        <span className={KEY_ICON_CLASS}>
          <span className="sr-only">案 </span>
          {option.key}
        </span>
        <div data-key={`options[${option.key}].content`} className="flex min-h-6 min-w-0 flex-1 items-center">
          {compare && before?.content !== option.content ? <KeyDiff was={before?.content ?? null} now={option.content} /> : <ValueText value={option.content} commentKey={`options[${option.key}].content`} />}
        </div>
        {recommended ? (
          <span className={cn(BADGE_CLASS, "border-mark-line text-mark")}>
            <Icon name="star" className="size-3" />
            推奨
          </span>
        ) : null}
        <ResultBadge before={before} option={option} compare={compare} />
        {choose === undefined ? null : <ChooseToggle optionKey={option.key} chosen={chosen} sent={sent} onChoose={choose.onChoose} onCancel={choose.onCancel} />}
        {mark}
      </div>
      {rows.length > 0 ? (
        <dl className="mt-1 grid grid-cols-meta items-baseline gap-x-2 text-small">
          {rows.map(({ label, field, value, was }) => (
            <div key={field} className="contents">
              <dt className="text-muted-foreground">{label}</dt>
              <dd data-key={`options[${option.key}].${field}`}>{compare && was !== value ? <KeyDiff was={was ?? null} now={value ?? null} /> : <ValueText value={value} commentKey={`options[${option.key}].${field}`} />}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
};

/** 採用・不採用のバッジ（差分の表示の間は前の値と今の値） */
const ResultBadge = ({ before, option, compare }: { before: Option | undefined; option: Option; compare: boolean }) => {
  const result = resultOf(option);
  if (compare && resultOf(before) !== result) return <KeyDiff was={resultOf(before)} now={result} plain />;
  if (result === null) return null;
  return <span className={cn(BADGE_CLASS, option.adopted === true ? "border-mark-line bg-mark-weak text-mark" : "border-border text-muted-foreground")}>{result}</span>;
};

export const OptionList = ({ options, previous, marks = {}, choice = null, onChoose, onCancelChoice, choosableKeys }: OptionListProps) => {
  const compare = previous !== null;
  const removed = (previous ?? []).filter((entry) => !options.some((option) => option.key === entry.key));
  const decided = options.some((option) => option.adopted === true);
  // 選ぶ操作は onChoose を受けたときだけ出す（選べる状態かは使用する側が今の状態で決め、差分の表示の間も今の案にある記号のカードに出す）
  const choosable = (key: string): boolean => choosableKeys === undefined || choosableKeys.has(key);
  return (
    <div className="flex flex-col gap-2">
      {options.map((option) => (
        <OptionCard
          key={option.key}
          option={option}
          before={previous?.find((entry) => entry.key === option.key)}
          compare={compare}
          decided={decided}
          mark={marks[option.key]}
          {...(onChoose !== undefined && choosable(option.key) ? { choose: { chosen: choice?.key === option.key, sent: choice?.key === option.key && choice.sent === true, onChoose, onCancel: onCancelChoice } } : {})}
        />
      ))}
      {removed.map((option) => (
        <div key={option.key} className="flex gap-2 rounded-control border border-border-soft p-2">
          <span className="font-mono text-small font-semibold">{option.key}</span>
          <del className="df-was">
            <span className="sr-only">消した案: </span>
            {option.content}
          </del>
        </div>
      ))}
    </div>
  );
};
