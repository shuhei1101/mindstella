// 確認ダイアログ。`await confirm({ ... })` で、確定なら true・取り消しなら false を返却する
import { AlertDialog } from "@base-ui/react/alert-dialog";
import { createContext, useContext, useRef, useState, type ReactNode } from "react";

import { Button } from "@/shared/components/ui/button";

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
      <AlertDialog.Root
        open={options !== null}
        onOpenChange={(open) => {
          // Esc で閉じたら取り消しとして扱う
          if (!open) settle(false);
        }}
      >
        <AlertDialog.Portal>
          <AlertDialog.Backdrop className="fixed inset-0 z-40 bg-foreground/40" />
          <AlertDialog.Popup className="fixed top-1/2 left-1/2 z-50 flex w-full max-w-md -translate-1/2 flex-col gap-3 rounded-card border border-border bg-popover p-4 text-popover-foreground shadow-lg">
            {/* eslint-disable-next-line no-restricted-syntax -- 確認の質問は呼び出す部品が持つ固定の文言で、記録の文字ではない */}
            <AlertDialog.Title className="m-0 text-body font-medium">{options?.title}</AlertDialog.Title>
            {options?.description === undefined ? null : <AlertDialog.Description className="m-0 text-small text-muted-foreground">{options.description}</AlertDialog.Description>}
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => { settle(false); }}>
                {options?.cancelText ?? "キャンセル"}
              </Button>
              <Button variant={options?.variant ?? "default"} onClick={() => { settle(true); }}>
                {options?.confirmText ?? "OK"}
              </Button>
            </div>
          </AlertDialog.Popup>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </ConfirmContext>
  );
};

/** 確認ダイアログを開く関数を返却する。ConfirmDialogProvider の外で呼ぶとエラーにする */
export const useConfirmDialog = (): Confirm => {
  const confirm = useContext(ConfirmContext);
  if (confirm === null) throw new Error("useConfirmDialog は ConfirmDialogProvider の中で呼んでください");
  return confirm;
};
