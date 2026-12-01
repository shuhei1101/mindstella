// 録音の取り消しの確認。確認したときだけ録音を破棄する。外側の押下では閉じず、Esc と「キャンセル」で閉じて録音を残す。狭い幅でも左右に画面の余白を保つ
import { useRef } from "react";

import { Button } from "@/shared/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/components/ui/dialog";

export type VoiceCancelDialogProps = {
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
  const keepRef = useRef<HTMLButtonElement>(null);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} disablePointerDismissal>
      <DialogContent initialFocus={keepRef} className="w-11/12 max-w-sm" role="alertdialog">
        {/* eslint-disable-next-line no-restricted-syntax -- 固定の文言で、記録の文字ではない */}
        <DialogTitle className="m-0 mb-2 text-h2 font-semibold">{text.title}</DialogTitle>
        <DialogDescription className="m-0 mb-4 text-small text-muted-foreground">{text.description}</DialogDescription>
        <div className="flex justify-end gap-2">
          <Button ref={keepRef} variant="ghost" onClick={() => onOpenChange(false)}>
            キャンセル
          </Button>
          <Button variant="destructive" onClick={onConfirm}>
            {text.confirm}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};
