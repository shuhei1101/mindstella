// 変更履歴のモーダル（部品設計『変更履歴.tsx』）。差分の表示で比べる時点を、日時・説明・変わった項目の数つきで新しい順に並べ、1 つ選ばせる
import { ActionIcon, Button, Modal, VisuallyHidden } from "@mantine/core";

import { Icon } from "@/shared/components/icon";

import classes from "./history-dialog.module.css";

/** モーダルに並べる時点 1 つ（`external` が真ならほかのセッションの書き込みのまとまり） */
export type HistoryPoint = { sel: string; name: string; sub: string; count?: number; external?: boolean; unread?: boolean };

/** 外部の変更のまとまりに付ける札の文言 */
const EXTERNAL_TAG = "外部の変更";

type HistoryDialogProps = {
  points: HistoryPoint[];
  current: string;
  onSelect: (sel: string) => void;
  onClose: () => void;
  /** 「すべて既読にする」を押したとき。引き渡したときだけボタンを出す */
  onMarkAllRead?: () => void;
};

export const HistoryDialog = ({ points, current, onSelect, onClose, onMarkAllRead }: HistoryDialogProps) => {
  const unreadCount = points.filter((point) => point.unread === true).length;
  return (
  <Modal.Root opened onClose={onClose}>
    <Modal.Overlay />
    <Modal.Content>
      <Modal.Header className={classes.header}>
        <Modal.Title className={classes.title}>変更履歴</Modal.Title>
        <ActionIcon variant="subtle" aria-label="変更履歴を閉じる" onClick={onClose}>
          <Icon name="x" />
        </ActionIcon>
      </Modal.Header>
      {onMarkAllRead === undefined ? null : (
        <div className={classes.unreadBar}>
          <span className={classes.unreadCount}>{unreadCount === 0 ? "未読はありません" : `未読 ${String(unreadCount)} 件`}</span>
          <Button variant="default" disabled={unreadCount === 0} onClick={onMarkAllRead}>
            すべて既読にする
          </Button>
        </div>
      )}
      <ul className={classes.points}>
        {points.map((point) => {
          const selected = point.sel === current;
          return (
            <li key={point.sel}>
              <button
                // 開いたときに今選んでいる時点の行へフォーカスを配置する
                data-autofocus={selected || undefined}
                type="button"
                data-sel={point.sel}
                aria-current={selected ? "true" : undefined}
                onClick={() => {
                  onSelect(point.sel);
                  onClose();
                }}
                className={classes.point}
              >
                <span aria-hidden="true" className={classes.check}>
                  {selected ? <Icon name="check" /> : null}
                </span>
                <span className={classes.body}>
                  <span data-unread={point.unread === true || undefined} className={classes.name}>
                    {point.unread === true ? (
                      <>
                        <span aria-hidden="true" className={classes.unreadMark} />
                        <VisuallyHidden>未読 </VisuallyHidden>
                      </>
                    ) : null}
                    {point.name}
                    {point.external === true ? (
                      <>
                        {" "}
                        <span className={classes.external}>{EXTERNAL_TAG}</span>
                      </>
                    ) : null}
                  </span>
                  <span className={classes.sub}>{point.sub}</span>
                </span>
                {point.count === undefined ? null : <span className={classes.count}>{point.count} 件</span>}
              </button>
            </li>
          );
        })}
      </ul>
    </Modal.Content>
  </Modal.Root>
);
};
