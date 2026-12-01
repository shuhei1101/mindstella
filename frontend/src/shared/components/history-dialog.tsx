// 変更履歴のモーダル（部品設計『変更履歴.tsx』）。差分の表示で比べる時点を、日時・説明・変わった項目の数つきで新しい順に並べ、1 つ選ばせる
import { useRef } from "react";

import { Icon } from "@/shared/components/icon";
import { Button } from "@/shared/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogTitle } from "@/shared/components/ui/dialog";
import { cn } from "@/shared/lib/cn";

/** モーダルに並べる時点 1 つ（`external` が真ならほかのセッションの書き込みのまとまり） */
export type HistoryPoint = { sel: string; name: string; sub: string; count?: number; external?: boolean; unread?: boolean };

/** 外部の変更のまとまりに付ける札の文言 */
const EXTERNAL_TAG = "外部の変更";

export type HistoryDialogProps = {
  points: HistoryPoint[];
  current: string;
  onSelect: (sel: string) => void;
  onClose: () => void;
  /** 「すべて既読にする」を押したとき。引き渡したときだけボタンを出す */
  onMarkAllRead?: () => void;
};

export const HistoryDialog = ({ points, current, onSelect, onClose, onMarkAllRead }: HistoryDialogProps) => {
  const unreadCount = points.filter((point) => point.unread === true).length;
  // 開いたときにフォーカスを配置する、今選んでいる時点の行
  const selectedRow = useRef<HTMLButtonElement>(null);
  return (
  <Dialog
    open
    onOpenChange={(open) => {
      if (!open) onClose();
    }}
  >
    <DialogContent initialFocus={selectedRow}>
      <div className="flex items-center justify-between border-b border-border-soft p-3">
        <DialogTitle className="text-h2 font-medium">変更履歴</DialogTitle>
        <DialogClose render={<Button variant="ghost" size="icon" aria-label="変更履歴を閉じる" />}>
          <Icon name="x" />
        </DialogClose>
      </div>
      {onMarkAllRead === undefined ? null : (
        <div className="flex items-center justify-between gap-2 border-b border-border-soft px-3 py-2">
          <span className="text-small text-muted-foreground">{unreadCount === 0 ? "未読はありません" : `未読 ${String(unreadCount)} 件`}</span>
          <Button variant="outline" disabled={unreadCount === 0} onClick={onMarkAllRead}>
            すべて既読にする
          </Button>
        </div>
      )}
      <ul className="max-h-96 overflow-auto p-1">
        {points.map((point) => {
          const selected = point.sel === current;
          return (
            <li key={point.sel}>
              <button
                ref={selected ? selectedRow : undefined}
                type="button"
                data-sel={point.sel}
                aria-current={selected ? "true" : undefined}
                onClick={() => {
                  onSelect(point.sel);
                  onClose();
                }}
                className="flex w-full cursor-pointer items-center gap-2 rounded-control p-2 text-left hover:bg-accent"
              >
                <span aria-hidden="true" className="w-4 flex-none">
                  {selected ? <Icon name="check" /> : null}
                </span>
                <span className="min-w-0 flex-1">
                  <span className={cn("block text-small wrap-break-word", point.unread === true ? "font-semibold" : "font-medium")}>
                    {point.unread === true ? (
                      <>
                        <span aria-hidden="true" className="mr-1.5 inline-block size-2 rounded-full bg-topbar-unread align-middle" />
                        <span className="sr-only">未読 </span>
                      </>
                    ) : null}
                    {point.name}
                    {point.external === true ? (
                      <>
                        {" "}
                        <span className="ml-1 inline-flex h-5 items-center rounded-sm border border-border px-1.5 align-middle text-xs font-medium text-muted-foreground">{EXTERNAL_TAG}</span>
                      </>
                    ) : null}
                  </span>
                  <span className="block truncate text-xs text-muted-foreground">{point.sub}</span>
                </span>
                {point.count === undefined ? null : <span className="flex-none font-mono text-xs whitespace-nowrap text-muted-foreground">{point.count} 件</span>}
              </button>
            </li>
          );
        })}
      </ul>
    </DialogContent>
  </Dialog>
);
};
