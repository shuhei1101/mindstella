// 既定の保存の確認（画面設計『既定の保存の確認』）。ワークスペースの既定として保存する前に、今の既定と保存する値を並べるモーダル
import { useState } from "react";

import { SettingsConfirm, type DisplayValue } from "@/features/settings/display-settings/components/settings-confirm";
import { useSaveDisplayDefault } from "@/features/settings/display-settings/use-save-display-default";
import { ModalFrame } from "@/shared/components/modal-frame";
import type { ReturnFocusTo } from "@/shared/hooks/use-focus-return";
import { AppError } from "@/shared/core/app-error";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";

type SettingsConfirmDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  from: DisplayValue;
  to: DisplayValue;
  /** 保存した日時（UTC の ISO 8601） */
  onSaved: (at: string) => void;
  /** 閉じた後にフォーカスを移す候補 */
  returnFocusTo: ReturnFocusTo;
};

export const SettingsConfirmDialog = ({ open, onOpenChange, from, to, onSaved, returnFocusTo }: SettingsConfirmDialogProps) => {
  const save = useSaveDisplayDefault();
  const flight = useSingleFlight();
  const [error, setError] = useState<string | null>(null);
  const busy = save.isPending;
  const handleSave = (): void => {
    setError(null);
    flight.run({ task: () => save.mutateAsync(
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
    ) });
  };
  return (
    <ModalFrame
      title="ワークスペースの既定を書き換えますか"
      opened={open}
      returnFocusTo={returnFocusTo}
      onClose={() => {
        // 保存している間は閉じない
        if (!busy) onOpenChange(false);
      }}
    >
      <SettingsConfirm from={from} to={to} busy={busy} error={error} onSave={handleSave} onCancel={() => { onOpenChange(false); }} />
    </ModalFrame>
  );
};
