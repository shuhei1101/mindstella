// プリセットの保存（部品設計『プリセットの保存.tsx』）。今の絞り込みのタグの条件に名前を付けて、プリセットとして保存する
import { Button, Input } from "@mantine/core";
import { useId, useState } from "react";

import { Icon } from "@/shared/components/icon";
import fieldStyles from "@/shared/styles/field.module.css";

import classes from "./preset-save.module.css";

/** 保存の結果。失敗したときは入力欄の下に出す文 */
export type PresetSaveResult = { error: string | null };

export type PresetSaveProps = {
  /** 今の絞り込みにタグの条件があるか。無ければ保存できない */
  hasTagCondition: boolean;
  /** タグの条件のほかに、状態・種類・列の文字の条件があるか。あれば、タグの条件だけを保存する旨を出す */
  hasOtherConditions: boolean;
  /** 名前を受けて保存する。失敗したら理由を返却する */
  onSave: (name: string) => Promise<PresetSaveResult>;
  /** 最初から入力欄を開いた状態で出す（ストーリー用） */
  defaultOpen?: boolean;
  /** 最初に出すエラー（ストーリー用） */
  defaultError?: string | null;
  /** 最初に入れておく名前（ストーリー用） */
  defaultName?: string;
};

export const PresetSave = ({ hasTagCondition, hasOtherConditions, onSave, defaultOpen = false, defaultError = null, defaultName = "" }: PresetSaveProps) => {
  const [open, setOpen] = useState(defaultOpen);
  const [name, setName] = useState(defaultName);
  const [error, setError] = useState<string | null>(defaultError);
  const [saving, setSaving] = useState(false);
  const inputId = useId();
  const errorId = useId();
  const reasonId = useId();
  if (!open) {
    return (
      <div className={classes.trigger}>
        <Button
          variant="default"
          aria-disabled={!hasTagCondition}
          aria-describedby={hasTagCondition ? undefined : reasonId}
          className={classes.open}
          onClick={() => {
            if (hasTagCondition) setOpen(true);
          }}
        >
          <Icon name="plus" />
          <span>プリセットとして保存</span>
        </Button>
        {hasTagCondition ? null : (
          <p id={reasonId} className={classes.note}>
            タグの条件を選ぶと、プリセットとして保存できます。
          </p>
        )}
      </div>
    );
  }
  const submit = async (): Promise<void> => {
    if (saving) return;
    if (name.trim() === "") {
      setError("プリセットの名前を入れてください。");
      return;
    }
    setSaving(true);
    const result = await onSave(name.trim());
    setSaving(false);
    setError(result.error);
    if (result.error === null) {
      setOpen(false);
      setName("");
    }
  };
  return (
    <form
      className={classes.form}
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <Input.Label htmlFor={inputId} required>
        プリセットの名前
      </Input.Label>
      <input className={fieldStyles.field}
        id={inputId}
        value={name}
        autoComplete="off"
        // `required` ではブラウザの検証が送信を止め、入力欄の下の文を出せない
        aria-required="true"
        aria-invalid={error !== null}
        aria-describedby={error === null ? undefined : errorId}
        onChange={(event) => {
          setName(event.target.value);
        }}
      />
      {error === null ? null : (
        <p id={errorId} className={classes.error}>
          {error}
        </p>
      )}
      {hasOtherConditions ? <p className={classes.note}>タグの条件だけを保存します。状態・種類・文字の条件は保存しません。</p> : null}
      <div className={classes.actions}>
        <Button
          type="button"
          variant="subtle"
          onClick={() => {
            setOpen(false);
            setError(null);
          }}
        >
          キャンセル
        </Button>
        <Button type="submit" aria-disabled={saving} className={classes.save}>
          {saving ? "保存中…" : "保存"}
        </Button>
      </div>
    </form>
  );
};
