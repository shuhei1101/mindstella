// 案の選択のマーカー（部品設計『案の選択のマーカー.tsx』）。利用者が案を選んだ検討事項に出す。どの案を選んだかは出さない
import { VisuallyHidden } from "@mantine/core";

import { Icon } from "@/shared/components/icon";

import classes from "./choice-mark.module.css";

const SPOKEN = "案を選択済み";

export const ChoiceMark = () => (
  <span title={SPOKEN} className={classes.mark}>
    <Icon name="check" className={classes.icon} />
    <VisuallyHidden>{SPOKEN}</VisuallyHidden>
  </span>
);
