// 押せない間もフォーカスを受けて、理由をツールチップと読み上げの説明に出すボタン
import { ActionIcon, VisuallyHidden } from "@mantine/core";
import { useId, type ReactNode } from "react";

import classes from "./reason-button.module.css";

export type ReasonButtonProps = {
  /** 読み上げの名前と、押せる間のツールチップ */
  label: string;
  /** 押せない理由。null のときは押せる */
  reason: string | null;
  onPress: () => void;
  children: ReactNode;
};

/** フォーカスを受けるため、disabled 属性ではなく aria-disabled にする */
export const ReasonButton = ({ label, reason, onPress, children }: ReasonButtonProps) => {
  const reasonId = useId();
  return (
    <>
      <ActionIcon
        variant="subtle"
        className={classes.unavailable}
        aria-label={label}
        aria-disabled={reason === null ? undefined : true}
        aria-describedby={reason === null ? undefined : reasonId}
        data-tooltip={reason ?? label}
        onClick={() => { if (reason === null) onPress(); }}
      >
        {children}
      </ActionIcon>
      {reason === null ? null : <VisuallyHidden id={reasonId}>{reason}</VisuallyHidden>}
    </>
  );
};
