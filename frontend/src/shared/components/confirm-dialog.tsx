// 確認ダイアログ。`await confirm({ ... })` で、確定なら true・取り消しなら false を返却する
import { createContext, useContext, useRef, useState, type ReactNode } from "react";

import { Button } from "@/shared/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/components/ui/dialog";

export type ConfirmOptions = {
  title: string;
  description?: string;
  confirmText?: string;
  cancelText?: string;
  variant?: "default" | "destructive";
};

export type Confirm = (options: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<Confirm | null>(null);

/** 確認ダイアログを 1 つ持ち、配下の部品に `useConfirmDialog` を使用させる */
export const ConfirmDialogProvider = ({ children }: { children: ReactNode }) => {
  const [options, setOptions] = useState<ConfirmOptions | null>(null);
  const resolver = useRef<((confirmed: boolean) => void) | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirm: Confirm = (next) =>
    new Promise((resolve) => {
      resolver.current = resolve;
      setOptions(next);
    });
  const settle = (confirmed: boolean): void => {
    resolver.current?.(confirmed);
    resolver.current = null;
    setOptions(null);
  };
  return (
    <ConfirmContext value={confirm}>
      {children}
      <Dialog
        open={options !== null}
        onOpenChange={(open) => {
          // Esc で閉じたら取り消しとして扱う
          if (!open) settle(false);
        }}
        disablePointerDismissal
      >
        {/* 狭い幅でも左右に画面の余白を保ち、開いたら取り消しのボタンへフォーカスを移す */}
        <DialogContent initialFocus={cancelRef} className="w-11/12 max-w-sm" role="alertdialog">
          {/* eslint-disable-next-line no-restricted-syntax -- 確認の質問は呼び出す部品が持つ固定の文言で、記録の文字ではない */}
          <DialogTitle className="m-0 mb-2 text-h2 font-semibold">{options?.title}</DialogTitle>
          {options?.description === undefined ? null : <DialogDescription className="m-0 mb-4 text-small text-muted-foreground">{options.description}</DialogDescription>}
          <div className="flex justify-end gap-2">
            <Button ref={cancelRef} variant="ghost" onClick={() => { settle(false); }}>
              {options?.cancelText ?? "キャンセル"}
            </Button>
            <Button variant={options?.variant ?? "default"} onClick={() => { settle(true); }}>
              {options?.confirmText ?? "OK"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </ConfirmContext>
  );
};

/** 確認ダイアログを開く関数を返却する。ConfirmDialogProvider の外で呼ぶとエラーにする */
export const useConfirmDialog = (): Confirm => {
  const confirm = useContext(ConfirmContext);
  if (confirm === null) throw new Error("useConfirmDialog は ConfirmDialogProvider の中で呼んでください");
  return confirm;
};
