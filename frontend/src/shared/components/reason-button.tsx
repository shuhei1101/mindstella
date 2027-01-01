// 押せない間もフォーカスを受けて、理由をツールチップと読み上げの説明に出すボタン
import type { ReactNode } from "react";

export type ReasonButtonProps = {
  /** 読み上げの名前と、押せる間のツールチップ */
  label: string;
  /** 押せない理由。null のときは押せる */
  reason: string | null;
  onPress: () => void;
  children: ReactNode;
};

/** フォーカスを受けるため、disabled 属性ではなく aria-disabled にする */
export const ReasonButton = (_props: ReasonButtonProps): ReactNode => {
  throw new Error("ReasonButton は未実装です");
};
