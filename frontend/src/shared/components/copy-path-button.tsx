// パスのコピーのボタン（部品設計『パスのコピーのボタン』）。絶対パスをクリップボードへ書き込み、結果をボタンの上で示す
import { useEffect, useRef, useState } from "react";

import { Icon } from "@/shared/components/icon";
import { Button } from "@/shared/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/shared/components/ui/popover";
import { cn } from "@/shared/lib/cn";

/** コピーできたと示す時間（ミリ秒） */
export const COPIED_RESET_MS = 2000;

const COPIED_TEXT = "コピーしました";
const FAILED_TEXT =
  "パスをコピーできませんでした。下のパスを選んでコピーしてください。";

type CopyStatus = "idle" | "copied" | "failed";

export type CopyPathButtonProps = {
  /** コピーする絶対パス */
  path: string;
  /** 読み上げの名前と待機の間の title */
  label: string;
  className?: string;
};

export const CopyPathButton = ({
  path,
  label,
  className,
}: CopyPathButtonProps) => {
  const [status, setStatus] = useState<CopyStatus>("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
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
      if (clipboard === undefined)
        throw new Error("navigator.clipboard がありません");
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
    <Popover
      open={status === "failed"}
      onOpenChange={(open) => {
        if (!open) setStatus("idle");
      }}
    >
      <PopoverTrigger
        render={
          <Button
            variant="ghost"
            size="icon"
            aria-label={label}
            title={status === "copied" ? COPIED_TEXT : label}
            className={cn("flex-none", className)}
            onClick={(event) => {
              // 開閉は書き込みの結果で決める
              event.preventDefault();
              void copy();
            }}
          />
        }
      >
        <Icon name={status === "copied" ? "check" : "copy"} />
      </PopoverTrigger>
      <span role="status" className="sr-only">
        {status === "copied" ? COPIED_TEXT : ""}
      </span>
      <PopoverContent
        align="end"
        className="grid w-96 max-w-viewport-inset gap-2"
      >
        <p role="alert" className="m-0 flex items-start gap-1 text-small">
          <Icon name="alert" className="mt-0.5 flex-none text-destructive" />
          {FAILED_TEXT}
        </p>
        <input
          ref={selectAll}
          type="text"
          readOnly
          aria-label={label}
          value={path}
          className="h-8 min-w-0 rounded-control border border-input bg-card px-2 font-mono text-small"
        />
      </PopoverContent>
    </Popover>
  );
};
