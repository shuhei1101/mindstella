// 取り下げの札（部品設計『取り下げの札.tsx』）。× のマーカーは読み上げに出さず、「取り下げ」の文字で伝える
import { OutlineBadge } from "@/shared/components/outline-badge";

import classes from "./withdrawn-badge.module.css";

type WithdrawnBadgeProps = { large?: boolean };

export const WithdrawnBadge = ({ large = false }: WithdrawnBadgeProps) => <OutlineBadge label="取り下げ" icon="x" size={large ? "md" : "sm"} className={classes.badge} />;
