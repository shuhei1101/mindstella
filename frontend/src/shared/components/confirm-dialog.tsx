// 確認ダイアログ。`await confirm({ ... })` で、確定なら true・取り消しなら false を返却する。開いている確認の内容は @mantine/modals が持つ
import { rem } from "@mantine/core";
import { ModalsProvider, modals } from "@mantine/modals";
import { createContext, useContext, type ReactNode } from "react";

import classes from "./confirm-dialog.module.css";
import frame from "./modal-frame.module.css";

export type ConfirmOptions = {
  title: string;
  description?: string;
  confirmText?: string;
  cancelText?: string;
  variant?: "default" | "destructive";
};

export type Confirm = (options: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<Confirm | null>(null);

/** 確認ダイアログを開き、確定のボタンで true、取り消しのボタン・Esc で false にして解決する */
const confirm: Confirm = (options) =>
  new Promise((resolve) => {
    let settled = false;
    const settle = (confirmed: boolean): void => {
      if (settled) return;
      settled = true;
      resolve(confirmed);
    };
    modals.openConfirmModal({
      title: options.title,
      children: options.description === undefined ? null : <p className={frame.description}>{options.description}</p>,
      labels: { confirm: options.confirmText ?? "OK", cancel: options.cancelText ?? "キャンセル" },
      closeOnClickOutside: false,
      // 閉じる操作は取り消しのボタンと Esc で足り、右上の閉じるボタンを出さない
      withCloseButton: false,
      // 取り消せない操作の確認なので、開いたら取り消しのボタンへフォーカスを移す
      cancelProps: { variant: "subtle", "data-autofocus": true },
      confirmProps: options.variant === "destructive" ? { color: "red" } : {},
      classNames: { content: classes.content, header: frame.header, title: frame.title },
      groupProps: { mt: 0, gap: rem(8) },
      onConfirm: () => { settle(true); },
      onCancel: () => { settle(false); },
      onClose: () => { settle(false); },
    });
  });

/** `@mantine/modals` の ModalsProvider を包み、配下の部品に `useConfirmDialog` を使用させる */
export const ConfirmDialogProvider = ({ children }: { children: ReactNode }) => (
  <ModalsProvider>
    <ConfirmContext value={confirm}>{children}</ConfirmContext>
  </ModalsProvider>
);

/** 確認ダイアログを開く関数を返却する。ConfirmDialogProvider の外で呼ぶとエラーにする */
export const useConfirmDialog = (): Confirm => {
  const value = useContext(ConfirmContext);
  if (value === null) throw new Error("useConfirmDialog は ConfirmDialogProvider の中で呼んでください");
  return value;
};
