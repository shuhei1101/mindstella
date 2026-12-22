// 既定の保存の確認の中身（部品設計『既定の保存の確認し.tsx』）。今の既定と保存する値を並べ、「取り消す」「保存する」を配置する
import { Button, VisuallyHidden } from "@mantine/core";

import { Icon } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";
import { kindsText } from "@/shared/core/display";
import type { Kind } from "@/shared/core/kinds";
import { PendingButton } from "@/shared/components/pending-button";

import classes from "./settings-confirm.module.css";

/** 並べる値（表示する種類） */
export type DisplayValue = { visibleKinds: readonly Kind[] };

type SettingsConfirmProps = {
  from: DisplayValue;
  to: DisplayValue;
  busy: boolean;
  error: string | null;
  onSave: () => void;
  onCancel: () => void;
};

/** 確認の 1 行。変える項目は今の既定と保存する値を、変えない項目は今の値と「変えない」を出す */
const ConfirmRow = ({ label, from, to }: { label: string; from: string; to: string }) => (
  <div data-part="row" className={classes.row}>
    <dt className={classes.term}>{label}</dt>
    <dd className={classes.value}>
      {from === to ? (
        <>
          <span>{to}</span>
          <OutlineBadge label="変えない" size="md" className={classes.unchanged} />
        </>
      ) : (
        <>
          <span>
            <VisuallyHidden>今の既定 </VisuallyHidden>
            {from}
          </span>
          <Icon name="arrow" />
          <span className={classes.label2}>
            <VisuallyHidden>保存する値 </VisuallyHidden>
            {to}
          </span>
        </>
      )}
    </dd>
  </div>
);

export const SettingsConfirm = ({ from, to, busy, error, onSave, onCancel }: SettingsConfirmProps) => {
  return (
    <div className={classes.box}>
      <p className={classes.text}>このワークスペースを開く全員の既定が変わります。表示の設定を自分で変えている人には、変えた項目は当たりません。</p>
      <dl className={classes.list}>
        <ConfirmRow label="表示する種類" from={kindsText(new Set(from.visibleKinds))} to={kindsText(new Set(to.visibleKinds))} />
      </dl>
      {error === null ? null : (
        <div role="alert" data-part="error" className={classes.error}>
          <Icon name="alert" className={classes.icon} />
          <span>{error}</span>
        </div>
      )}
      <div data-part="actions" className={classes.actions}>
        <Button ref={(element: HTMLButtonElement | null) => { element?.focus(); }} variant="subtle" disabled={busy} onClick={onCancel}>
          取り消す
        </Button>
        <PendingButton pending={busy} onClick={onSave}>
          保存する
        </PendingButton>
      </div>
    </div>
  );
};
