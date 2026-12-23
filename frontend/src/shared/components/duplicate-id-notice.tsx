// 重なった ID の通知（部品設計『重なった ID の通知.tsx』）。トップバーの下のバーに、同じ ID の項目が 2 件になったことと、その ID のリンク・閉じるボタンを出す。自動では閉じない
import { ActionIcon } from "@mantine/core";
import { Fragment } from "react";

import { BandFold } from "@/shared/components/band-fold";
import { Icon } from "@/shared/components/icon";

import classes from "./duplicate-id-notice.module.css";

type DuplicateIdNoticeProps = {
  /** 重なった ID と、その項目の種類の名前。空なら何も出さない */
  ids: { id: string; kind: string }[];
  onOpen?: ((id: string) => void) | undefined;
  onClose?: (() => void) | undefined;
};

export const DuplicateIdNotice = ({ ids, onOpen, onClose }: DuplicateIdNoticeProps) => {
  if (ids.length === 0) return null;
  return (
    <div role="alert" className={classes.notice}>
      <Icon name="alert" className={classes.icon} />
      <BandFold>
        <strong className={classes.heading}>同じ ID の項目が 2 件あります</strong>
        ほかのセッションの書き込みで、
        {ids.map(({ id, kind }, index) => (
          <Fragment key={id}>
            {index > 0 ? "、" : null}
            {kind}{" "}
            <a
              href={`#id=${encodeURIComponent(id)}`}
              className={classes.link}
              onClick={(event) => {
                event.preventDefault();
                onOpen?.(id);
              }}
            >
              {id}
            </a>
          </Fragment>
        ))}
        {" "}が重なりました。片方の ID を変更してください。
      </BandFold>
      <ActionIcon variant="subtle" className={classes.close} aria-label="通知を閉じる" data-tooltip="通知を閉じる" onClick={onClose}>
        <Icon name="x" />
      </ActionIcon>
    </div>
  );
};
