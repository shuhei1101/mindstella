// 詳細の全画面（画面設計『詳細の全画面.tsx』）。詳細パネルの中身を中央のモーダルで大きく出す
import { Modal } from "@mantine/core";

import { DetailContent, type DetailContentProps } from "@/features/detail/detail-panel/detail-panel";
import type { RecordIndex } from "@/shared/core/records";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";

import classes from "./detail-fullscreen.module.css";

type DetailFullscreenProps = { id: string; index: RecordIndex } & Pick<DetailContentProps, "selection" | "onSelectTab">;

export const DetailFullscreen = ({ id, index, selection, onSelectTab }: DetailFullscreenProps) => {
  const { setFull } = usePreviewSearch();
  return (
    // 窓の 90% の幅と高さで、上下左右に窓の 5% の間を空けて中央に出す
    <Modal.Root opened size="90%" onClose={() => { setFull(false); }}>
      <Modal.Overlay />
      <Modal.Content classNames={{ content: classes.content }}>
        {/* eslint-disable-next-line no-restricted-syntax -- 読み上げだけのダイアログの名前で、中の ID をリンクにしない（タイトルのリンクは詳細の中身が描く） */}
        <Modal.Title className={classes.title}>{index.byId.get(id)?.item.title}</Modal.Title>
        <DetailContent key={id} id={id} index={index} full selection={selection} onSelectTab={onSelectTab} />
      </Modal.Content>
    </Modal.Root>
  );
};
