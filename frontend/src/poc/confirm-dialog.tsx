// PoC: 確認ダイアログ（ModalsProvider を包み、openConfirmModal で開く）
import { ModalsProvider, modals } from "@mantine/modals";
import { createContext, useContext, type ReactNode } from "react";

export type ConfirmOptions = {
  title: string;
  description?: string;
  confirmText?: string;
  cancelText?: string;
  variant?: "default" | "destructive";
};

export type Confirm = (options: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<Confirm | null>(null);

const confirm: Confirm = ({ title, description, confirmText = "OK", cancelText = "キャンセル", variant = "default" }) =>
  new Promise((resolve) => {
    let settled = false;
    const settle = (value: boolean): void => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    modals.openConfirmModal({
      title,
      children: description,
      labels: { confirm: confirmText, cancel: cancelText },
      closeOnClickOutside: false,
      size: "min(91.6667vw, 24rem)",
      cancelProps: { "data-autofocus": true },
      ...(variant === "destructive" ? { confirmProps: { color: "red" } } : {}),
      onConfirm: () => {
        settle(true);
      },
      onCancel: () => {
        settle(false);
      },
      onClose: () => {
        settle(false);
      },
    });
  });

type ConfirmDialogProviderProps = { children: ReactNode };

export const ConfirmDialogProvider = ({ children }: ConfirmDialogProviderProps) => (
  <ModalsProvider>
    <ConfirmContext value={confirm}>{children}</ConfirmContext>
  </ModalsProvider>
);

export const useConfirmDialog = (): Confirm => {
  const value = useContext(ConfirmContext);
  if (value === null) throw new Error("useConfirmDialog は ConfirmDialogProvider の中で呼んでください");
  return value;
};
