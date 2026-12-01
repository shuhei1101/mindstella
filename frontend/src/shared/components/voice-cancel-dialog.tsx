// 録音の取り消しの確認。確認したときだけ録音を破棄する。外側の押下では閉じず、Esc と「キャンセル」で閉じて録音を残す。狭い幅でも左右に画面の余白を保つ
import { useRef } from "react";

import { Button } from "@/shared/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/components/ui/dialog";

export type VoiceCancelDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 「録音を取り消す」を押したとき */
  onConfirm: () => void;
};

export const VoiceCancelDialog = ({ open, onOpenChange, onConfirm }: VoiceCancelDialogProps) => {
  // 取り消せない操作の確認なので、開いたら「キャンセル」へフォーカスを移す
  const keepRef = useRef<HTMLButtonElement>(null);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} disablePointerDismissal>
      <DialogContent initialFocus={keepRef} className="w-11/12 max-w-sm" role="alertdialog">
        <DialogTitle className="m-0 mb-2 text-h2 font-semibold">録音を取り消しますか</DialogTitle>
        <DialogDescription className="m-0 mb-4 text-small text-muted-foreground">話した内容は文字起こしせずに破棄します。</DialogDescription>
        <div className="flex justify-end gap-2">
          <Button ref={keepRef} variant="ghost" onClick={() => onOpenChange(false)}>
            キャンセル
          </Button>
          <Button variant="destructive" onClick={onConfirm}>
            録音を取り消す
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};
