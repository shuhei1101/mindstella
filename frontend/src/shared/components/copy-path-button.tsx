// パスのコピーのボタン（部品設計『パスのコピーのボタン』）。絶対パスをクリップボードへ書き込み、結果をボタンの上で示す
import { ActionIcon, Popover, TextInput, VisuallyHidden } from "@mantine/core";
import { useEffect, useId, useRef, useState } from "react";

import { Icon } from "@/shared/components/icon";

import classes from "./copy-path-button.module.css";

/** コピーできたと示す時間（ミリ秒） */
export const COPIED_RESET_MS = 2000;

const COPIED_TEXT = "コピーしました";
const FAILED_TEXT = "パスをコピーできませんでした。下のパスを選んでコピーしてください。";

type CopyStatus = "idle" | "copied" | "failed";

type CopyPathButtonProps = {
  /** コピーする絶対パス */
  path: string;
  /** 読み上げの名前と待機の間の title */
  label: string;
  className?: string;
  /** コピーできなかったときに出す文 */
  failedText?: string;
  /** 重ねる面（ポップオーバー）の中に配置するか。コピーできなかったときの表示を同じ面の中に描き、押しても外側の面を閉じさせない */
  nested?: boolean;
};

export const CopyPathButton = ({ path, label, className, failedText = FAILED_TEXT, nested = false }: CopyPathButtonProps) => {
  const [status, setStatus] = useState<CopyStatus>("idle");
  const messageId = useId();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const clearTimer = (): void => {
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
  };
  // アンマウントのときに待機へ戻すタイマーを解除する
  useEffect(() => clearTimer, []);
  const copy = async (): Promise<void> => {
    clearTimer();
    setStatus("idle");
    // 安全なコンテキストでないときは navigator.clipboard を持たない
    const clipboard = navigator.clipboard as Clipboard | undefined;
    try {
      if (clipboard === undefined) throw new Error("navigator.clipboard がありません");
      await clipboard.writeText(path);
    } catch {
      // 書き込めない: パスを出して手でコピーさせる
      setStatus("failed");
      return;
    }
    setStatus("copied");
    timer.current = setTimeout(() => {
      timer.current = null;
      setStatus("idle");
    }, COPIED_RESET_MS);
  };
  // ポップオーバーの入力欄が付いた時点で全文を選ぶ
  const selectAll = (node: HTMLInputElement | null): void => {
    node?.focus();
    node?.select();
  };
  return (
    // Esc で閉じたら、クリックでフォーカスを移さないブラウザでもコピーのボタンへフォーカスを戻す（Mantine の Esc の処理は開く前のフォーカスへ戻すため使用しない）
    <Popover
      opened={status === "failed"}
      position="bottom-end"
      // 幅は Mantine がドロップダウンの style に持つため、クラスでなく props で指定する
      width={nested ? "calc(100% - 2rem)" : "24rem"}
      withinPortal={!nested}
      returnFocus={false}
      closeOnEscape={false}
      onChange={(next) => {
        if (!next) setStatus("idle");
      }}
    >
      <Popover.Target>
        <ActionIcon
          ref={button}
          variant="subtle"
          aria-label={label}
          data-tooltip={status === "copied" ? COPIED_TEXT : label}
          className={`${classes.button} ${className ?? ""}`}
          onClick={() => { void copy(); }}
        >
          <Icon name={status === "copied" ? "check" : "copy"} />
        </ActionIcon>
      </Popover.Target>
      <VisuallyHidden role="status">{status === "copied" ? COPIED_TEXT : ""}</VisuallyHidden>
      <Popover.Dropdown
        aria-labelledby={messageId}
        className={classes.dropdown}
        onKeyDown={(event) => {
          if (event.key !== "Escape") return;
          setStatus("idle");
          button.current?.focus();
        }}
      >
        {/* `closeOnEscape` を使用しないと Mantine が付けない目印。モーダルとパネルが、この中の Esc で閉じないようにする */}
        <div data-mantine-escape-popover className={classes.content}>
          <p id={messageId} role="alert" className={classes.text}>
            <Icon name="alert" className={classes.icon} />
            {failedText}
          </p>
          <TextInput ref={selectAll} readOnly aria-label={label} value={path} classNames={{ input: classes.input }} />
        </div>
      </Popover.Dropdown>
    </Popover>
  );
};
