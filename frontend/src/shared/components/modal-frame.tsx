// モーダルの土台（部品設計『モーダルの土台.tsx』）。中身を持つモーダルが、幕・面・見出しの組み立てと読み上げの名前を共有する
import { ActionIcon, Modal, type ModalRootProps } from "@mantine/core";
import { useEffect, useEffectEvent, useRef, useState, type ReactNode, type RefObject } from "react";

import { Icon } from "@/shared/components/icon";
import { escapeStateOf } from "@/shared/core/escape-overlays";

import classes from "./modal-frame.module.css";

/** 閉じた後にフォーカスを移す候補を、優先する順に返却する関数 */
export type ReturnFocusTo = () => readonly (HTMLElement | null)[];

/** 候補を先頭から順に試し、フォーカスを受けた要素で終える。どれも受けなければ画面の `main` へ移す */
const focusFirst = (candidates: readonly (Element | null)[]): void => {
  for (const candidate of candidates) {
    if (!(candidate instanceof HTMLElement)) continue;
    candidate.focus();
    if (document.activeElement === candidate) return;
  }
  const main = document.querySelector("main");
  if (main === null) return;
  if (!main.hasAttribute("tabindex")) main.tabIndex = -1;
  main.focus({ preventScroll: true });
};

/** 開く前にフォーカスがあった要素を覚え、閉じた後にフォーカスを移す。Mantine の `returnFocus` は、開いた状態で描き始めるモーダルと、元のボタンを描き直す画面では元へ戻せない */
const useFocusReturn = ({ opened, returnFocusTo }: { opened: boolean; returnFocusTo: ReturnFocusTo | undefined }): void => {
  const [recorded, setRecorded] = useState(() => ({ opened, element: opened ? document.activeElement : null }));
  // 中身がフォーカスを移す前に、開いた描画の間に記録する
  if (recorded.opened !== opened) setRecorded({ opened, element: opened ? document.activeElement : recorded.element });
  const latest = useRef(returnFocusTo);
  useEffect(() => {
    latest.current = returnFocusTo;
  });
  const { element } = recorded;
  useEffect(() => {
    if (!opened) return undefined;
    return () => {
      // 背面の inert は閉じた後の DOM の変化で解除されるため、次のタスクで移す
      window.setTimeout(() => {
        // 使用する側が別の要素へ移した
        if (document.activeElement !== document.body) return;
        const candidates = latest.current?.();
        if (candidates !== undefined) focusFirst(candidates);
        else if (element !== document.body) focusFirst([element]);
      });
    };
  }, [opened, element]);
};

/** 一番手前のモーダルのときのみ Esc で閉じる。Mantine の `closeOnEscape` は、mdmark の部品のツールチップと、上に重ねたモーダルを開いている間も閉じる */
const useFrontEscape = ({ opened, content, onClose }: { opened: boolean; content: RefObject<HTMLDivElement | null>; onClose: () => void }): void => {
  const close = useEffectEvent(onClose);
  useEffect(() => {
    if (!opened) return undefined;
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key !== "Escape" || event.isComposing) return;
      if (event.target instanceof Element && event.target.getAttribute("data-mantine-stop-propagation") === "true") return;
      const { overlay, modal } = escapeStateOf(event);
      if (!overlay && modal !== null && modal === content.current) close();
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => { window.removeEventListener("keydown", onKeyDown, true); };
  }, [opened, content]);
};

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
  /** Modal.Root へそのまま指定する配置の値 */
  modalProps?: Pick<ModalRootProps, "size" | "centered" | "xOffset" | "yOffset">;
  /** 閉じた後にフォーカスを移す候補を、優先する順に返却する。閉じた後の画面を描き終えてから呼ぶ。省くと、開く前にフォーカスがあった要素へ移す */
  returnFocusTo?: ReturnFocusTo;
  children: ReactNode;
};

export const ModalFrame = ({ title, opened = true, onClose, titleHidden = false, closeLabel, focusTitle = false, description, contentClassName, modalProps, returnFocusTo, children }: ModalFrameProps) => {
  useFocusReturn({ opened, returnFocusTo });
  const content = useRef<HTMLDivElement>(null);
  useFrontEscape({ opened, content, onClose });
  const heading = (
    <Modal.Title className={titleHidden ? classes.hiddenTitle : classes.title} {...(focusTitle ? { tabIndex: -1, "data-autofocus": true } : {})}>
      {/* eslint-disable-next-line no-restricted-syntax -- モーダルの名前で、中の ID をリンクにしない */}
      {title}
    </Modal.Title>
  );
  return (
    <Modal.Root opened={opened} onClose={onClose} returnFocus={false} closeOnEscape={false} {...modalProps}>
      <Modal.Overlay />
      <Modal.Content ref={content} classNames={contentClassName === undefined ? {} : { content: contentClassName }}>
        {titleHidden ? (
          heading
        ) : (
          <Modal.Header data-closable={closeLabel !== undefined || undefined} className={classes.header}>
            {heading}
            {closeLabel === undefined ? null : (
              <ActionIcon variant="subtle" aria-label={closeLabel} data-tooltip="閉じる（Esc）" aria-keyshortcuts="Escape" onClick={onClose}>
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
