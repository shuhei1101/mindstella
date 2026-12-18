// 取り下げの札（部品設計『取り下げの札.tsx』）。× のマーカーは読み上げに出さず、「取り下げ」の文字で伝える
import { Icon } from "@/shared/components/icon";

import classes from "./withdrawn-badge.module.css";

type WithdrawnBadgeProps = { large?: boolean };

export const WithdrawnBadge = ({ large = false }: WithdrawnBadgeProps) => (
  <span data-large={large || undefined} className={classes.badge}>
    <Icon name="x" className={classes.icon} />
    取り下げ
  </span>
);
