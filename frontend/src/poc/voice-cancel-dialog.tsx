// PoC: 録音の取り消しの確認（Modal の複合の API。Modal.Body に説明だけを入れ、ボタンは Modal.Body の外に置く）
import { Button, Group, Modal } from "@mantine/core";

type VoiceCancelDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
  /** 機構を外した構成（ボタンを Modal.Body に入れる） */
  buttonsInBody?: boolean;
};

export const VoiceCancelDialog = ({ open, onOpenChange, onConfirm, buttonsInBody = false }: VoiceCancelDialogProps) => {
  const buttons = (
    <Group justify="flex-end" gap="xs" px="md" pb="md">
      <Button
        variant="subtle"
        data-autofocus
        onClick={() => {
          onOpenChange(false);
        }}
      >
        キャンセル
      </Button>
      <Button color="red" onClick={onConfirm}>
        録音を取り消す
      </Button>
    </Group>
  );
  return (
    <Modal.Root
      opened={open}
      onClose={() => {
        onOpenChange(false);
      }}
      closeOnClickOutside={false}
      centered
    >
      <Modal.Overlay />
      <Modal.Content>
        <Modal.Header>
          <Modal.Title>録音を取り消しますか</Modal.Title>
        </Modal.Header>
        <Modal.Body>
          話した内容は文字起こしせずに破棄します。
          {buttonsInBody ? buttons : null}
        </Modal.Body>
        {buttonsInBody ? null : buttons}
      </Modal.Content>
    </Modal.Root>
  );
};
