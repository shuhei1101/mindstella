// 案の選択のマーカー（部品設計『案の選択のマーカー.tsx』）。利用者が案を選んだ検討事項に出す。どの案を選んだかは出さない
import { OutlineBadge } from "@/shared/components/outline-badge";

import classes from "./choice-mark.module.css";

export const ChoiceMark = () => <OutlineBadge label="案を選択済み" icon="check" iconOnly shape="pill" className={classes.mark} />;
