// 既定の保存の確認し（画面設計『既定の保存の確認し.tsx』）。ワークスペースの既定として保存する前に、今の既定と保存する値を並べるモーダル
import { Modal } from "@mantine/core";
import { useState } from "react";

import { SettingsConfirm, type DisplayValue } from "@/features/settings/display-settings/components/settings-confirm";
import { useSaveDisplayDefault } from "@/features/settings/display-settings/use-save-display-default";
import { AppError } from "@/shared/core/app-error";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";

import classes from "./settings-confirm-dialog.module.css";

type SettingsConfirmDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  from: DisplayValue;
  to: DisplayValue;
  /** 保存した日時（UTC の ISO 8601） */
  onSaved: (at: string) => void;
};

export const SettingsConfirmDialog = ({ open, onOpenChange, from, to, onSaved }: SettingsConfirmDialogProps) => {
  const save = useSaveDisplayDefault();
  const flight = useSingleFlight();
  const [error, setError] = useState<string | null>(null);
  const busy = save.isPending;
  const handleSave = (): void => {
    setError(null);
    flight.run(() => save.mutateAsync(
      { visible_kinds: [...to.visibleKinds] },
      {
        onSuccess: () => {
          onSaved(new Date().toISOString());
          onOpenChange(false);
        },
        onError: (reason) => {
          setError(reason instanceof AppError ? `保存できませんでした。${reason.message}` : "保存できませんでした。サーバーが止まっています。起動スクリプトで再起動し、画面を再読み込みしてから保存してください。");
        },
      },
    ));
  };
  return (
    <Modal.Root
      opened={open}
      onClose={() => {
        // 保存している間は閉じない
        if (!busy) onOpenChange(false);
      }}
    >
      <Modal.Overlay />
      <Modal.Content>
        <Modal.Header className={classes.header}>
          <Modal.Title className={classes.title}>ワークスペースの既定を書き換えますか</Modal.Title>
        </Modal.Header>
        <SettingsConfirm from={from} to={to} busy={busy} error={error} onSave={handleSave} onCancel={() => { onOpenChange(false); }} />
      </Modal.Content>
    </Modal.Root>
  );
};
