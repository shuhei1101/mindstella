// 案の選択のマーカー（部品設計『案の選択のマーカー.tsx』）。利用者が案を選んだ検討事項に出す。どの案を選んだかは出さない
import { Icon } from "@/shared/components/icon";

const SPOKEN = "案を選択済み";

export const ChoiceMark = () => (
  <span title={SPOKEN} className="inline-flex h-4.5 items-center rounded-full border border-mark-line bg-mark-weak px-1.5 text-xs text-mark">
    <Icon name="check" className="size-3" />
    <span className="sr-only">{SPOKEN}</span>
  </span>
);
