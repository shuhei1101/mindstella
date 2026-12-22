// 録音の取り消しの確認。確認したときだけ録音を破棄する。外側の押下では閉じず、Esc と「キャンセル」で閉じて録音を残す。狭い幅でも左右に画面の余白を保つ
import { Button } from "@mantine/core";

import { ModalFrame } from "@/shared/components/modal-frame";

import confirmDialog from "./confirm-dialog.module.css";
import classes from "./voice-cancel-dialog.module.css";

type VoiceCancelDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 「録音を取り消す」を押したとき */
  onConfirm: () => void;
  /** `cancel` は録音中の取り消し、`discard` は読み込み直した後に残っている録音の破棄 */
  variant?: "cancel" | "discard";
};

/** 確認の文言 */
const TEXT = {
  cancel: { title: "録音を取り消しますか", description: "話した内容は文字起こしせずに破棄します。", confirm: "録音を取り消す" },
  discard: { title: "残っている録音を破棄しますか", description: "話した内容は文字起こしせずに破棄します。", confirm: "録音を破棄" },
} as const satisfies Record<NonNullable<VoiceCancelDialogProps["variant"]>, { title: string; description: string; confirm: string }>;

export const VoiceCancelDialog = ({ open, onOpenChange, onConfirm, variant = "cancel" }: VoiceCancelDialogProps) => {
  const text = TEXT[variant];
  // 取り消せない操作の確認なので、開いたら「キャンセル」へフォーカスを移す
  return (
    <ModalFrame title={text.title} description={text.description} opened={open} onClose={() => { onOpenChange(false); }} contentClassName={confirmDialog.content} modalProps={{ closeOnClickOutside: false }}>
      <div className={classes.actions}>
        <Button variant="subtle" data-autofocus onClick={() => { onOpenChange(false); }}>
          キャンセル
        </Button>
        <Button color="red" onClick={onConfirm}>
          {text.confirm}
        </Button>
      </div>
    </ModalFrame>
  );
};
