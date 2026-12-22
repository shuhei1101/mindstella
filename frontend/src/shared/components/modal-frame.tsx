// モーダルの土台（部品設計『モーダルの土台.tsx』）。中身を持つモーダルが、幕・面・見出しの組み立てと読み上げの名前を共有する
import { ActionIcon, Modal, type ModalRootProps } from "@mantine/core";
import type { ReactNode } from "react";

import { Icon } from "@/shared/components/icon";

import classes from "./modal-frame.module.css";

type ModalFrameProps = {
  /** 見出し。読み上げの名前にもなる */
  title: string;
  opened?: boolean;
  /** 閉じるボタン・Esc・外側の押下で呼ぶ */
  onClose: () => void;
  /** 見出しを読み上げにのみ残すか */
  titleHidden?: boolean;
  /** 閉じるボタンの読み上げの名前。省くとボタンを出さない */
  closeLabel?: string;
  /** 開いたら見出しへフォーカスを移すか */
  focusTitle?: boolean;
  /** 見出しの下に出す説明 */
  description?: string;
  /** 面の大きさ・余白・中身の並びを指定するクラス */
  contentClassName?: string;
  /** Modal.Root へそのまま指定する配置と閉じ方の値 */
  modalProps?: Pick<ModalRootProps, "size" | "centered" | "xOffset" | "yOffset" | "returnFocus" | "closeOnClickOutside">;
  children: ReactNode;
};

export const ModalFrame = ({ title, opened = true, onClose, titleHidden = false, closeLabel, focusTitle = false, description, contentClassName, modalProps, children }: ModalFrameProps) => {
  const heading = (
    <Modal.Title className={titleHidden ? classes.hiddenTitle : classes.title} {...(focusTitle ? { tabIndex: -1, "data-autofocus": true } : {})}>
      {/* eslint-disable-next-line no-restricted-syntax -- モーダルの名前で、中の ID をリンクにしない */}
      {title}
    </Modal.Title>
  );
  return (
    <Modal.Root opened={opened} onClose={onClose} {...modalProps}>
      <Modal.Overlay />
      <Modal.Content classNames={contentClassName === undefined ? {} : { content: contentClassName }}>
        {titleHidden ? (
          heading
        ) : (
          <Modal.Header data-closable={closeLabel !== undefined || undefined} className={classes.header}>
            {heading}
            {closeLabel === undefined ? null : (
              <ActionIcon variant="subtle" aria-label={closeLabel} onClick={onClose}>
                <Icon name="x" />
              </ActionIcon>
            )}
          </Modal.Header>
        )}
        {/* aria-describedby は Modal.Body を指すため、説明のみを入れ、中身は外に配置する */}
        {description === undefined ? null : <Modal.Body className={classes.description}>{description}</Modal.Body>}
        {children}
      </Modal.Content>
    </Modal.Root>
  );
};
