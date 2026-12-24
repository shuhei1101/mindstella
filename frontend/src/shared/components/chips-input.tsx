// チップの入力（部品設計『チップの入力.tsx』）。値のチップと、値を追加する入力欄。項目のタグは主題のトグルを持つ
import { VisuallyHidden } from "@mantine/core";
import { useRef, useState } from "react";

import { Icon } from "@/shared/components/icon";
import type { Tag } from "@/shared/core/records";
import fieldStyles from "@/shared/styles/field.module.css";

import classes from "./chips-input.module.css";

type ChipsInputProps = {
  controlId: string;
  name: string;
  hint?: string;
  values: readonly (Tag | string)[];
  suggestions?: readonly string[] | null;
  monospace?: boolean;
  mainToggle?: boolean;
  disabled?: boolean;
  /** 追加する前に入れた値を確認する。`value` を返却したらその値を追加し、`error` を返却したら追加せず入力欄の直下に誤りを出す */
  validate?: ((value: string) => { error: string } | { value: string }) | undefined;
  onChange: (input: { values: (Tag | string)[]; removed: string | null }) => void;
};

const toTag = (value: Tag | string): Tag => {
  if (typeof value === "string") return { name: value };
  return value.main === true ? { name: value.name, main: true } : { name: value.name };
};

export const ChipsInput = ({ controlId, name, hint = "", values, suggestions = null, monospace = false, mainToggle = false, disabled = false, validate, onChange }: ChipsInputProps) => {
  const field = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const current = values.map(toTag);
  const output = (tags: Tag[]): (Tag | string)[] => (mainToggle ? tags : tags.map((tag) => tag.name));
  const addValue = (): void => {
    const input = field.current;
    if (input === null) return;
    const entered = input.value.trim();
    if (entered === "") return;
    const checked = validate === undefined ? { value: entered } : validate(entered);
    // 誤り: 追加せず、入れた値を入力欄に残して直下に誤りを出す
    if ("error" in checked) {
      setError(checked.error);
      return;
    }
    setError(null);
    input.value = "";
    if (current.some((tag) => tag.name === checked.value)) return;
    onChange({ values: output([...current, { name: checked.value }]), removed: null });
  };
  const listId = `${controlId}-list`;
  const errorId = `${controlId}-error`;
  return (
    <div role="group" aria-label={name} data-error={error !== null || undefined} className={classes.chips}>
      {current.map((entry, index) => (
        <span key={entry.name} data-mono={monospace || undefined} data-main={entry.main === true || undefined} className={classes.chip}>
          {mainToggle ? (
            <button
              type="button"
              disabled={disabled}
              aria-label={`${entry.name} を主題`}
              aria-pressed={entry.main === true}
              data-tooltip={entry.main === true ? "主題を解除" : "主題にする"}
              className={classes.mainToggle}
              onClick={() => {
                onChange({ values: output(current.map((tag, position) => (position !== index ? tag : tag.main === true ? { name: tag.name } : { name: tag.name, main: true }))), removed: null });
              }}
            >
              <Icon name={entry.main === true ? "main" : "mainOff"} className={classes.icon} />
              <VisuallyHidden>主題</VisuallyHidden>
            </button>
          ) : null}
          {entry.name}
          <button
            type="button"
            disabled={disabled}
            aria-label={`${entry.name} を解除`}
            data-tooltip={`${entry.name} を解除`}
            className={classes.remove}
            onClick={() => {
              onChange({ values: output(current.filter((_, position) => position !== index)), removed: entry.name });
            }}
          >
            <Icon name="x" className={classes.icon} />
          </button>
        </span>
      ))}
      <input
        ref={field}
        id={controlId}
        type="text"
        role="combobox"
        list={suggestions === null ? undefined : listId}
        placeholder={hint}
        aria-label={`${name}を追加`}
        aria-expanded={false}
        aria-controls={listId}
        aria-invalid={error === null ? undefined : true}
        aria-describedby={error === null ? undefined : errorId}
        autoComplete="off"
        disabled={disabled}
        className={`${fieldStyles.field} ${classes.field}`}
        onChange={() => {
          setError(null);
        }}
        onKeyDown={(event) => {
          if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
          event.preventDefault();
          addValue();
        }}
        onBlur={addValue}
      />
      {error === null ? null : (
        <p id={errorId} className={classes.error}>
          入力の誤り: {error}
        </p>
      )}
      {suggestions === null ? null : (
        <datalist id={listId}>
          {suggestions.map((tag) => (
            <option key={tag} value={tag} />
          ))}
        </datalist>
      )}
    </div>
  );
};
