// 詳細の全画面（画面設計『詳細の全画面.tsx』）。詳細パネルの中身を中央のモーダルで大きく出す
import { DetailContent, type DetailContentProps } from "@/features/detail/detail-panel/detail-panel";
import { ModalFrame } from "@/shared/components/modal-frame";
import type { RecordIndex } from "@/shared/core/records";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";

import classes from "./detail-fullscreen.module.css";

type DetailFullscreenProps = { id: string; index: RecordIndex } & Pick<DetailContentProps, "selection" | "onSelectTab">;

/** 閉じた後にフォーカスを移す候補。描き直した詳細パネルの「全画面表示」のボタンと、ボタンを出さない幅で受ける本文のスクロール領域 */
const panelTargets = () => ['button[aria-label="全画面表示"]', '[aria-label="詳細の本文"]'].map((selector) => document.querySelector<HTMLElement>(`aside[aria-label="詳細"] ${selector}`));

export const DetailFullscreen = ({ id, index, selection, onSelectTab }: DetailFullscreenProps) => {
  const { setFull } = usePreviewSearch();
  return (
    // 窓の 90% の幅と高さで、上下左右に窓の 5% の間を空けて中央に出す
    <ModalFrame title={index.byId.get(id)?.item.title ?? ""} titleHidden contentClassName={classes.content} modalProps={{ size: "90%" }} returnFocusTo={panelTargets} onClose={() => { setFull(false); }}>
      <DetailContent key={id} id={id} index={index} full selection={selection} onSelectTab={onSelectTab} />
    </ModalFrame>
  );
};
