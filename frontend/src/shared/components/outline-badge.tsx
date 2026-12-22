// 枠線つきの札（部品設計『枠線つきの札.tsx』）。マーカー・札の部品が、枠線・余白・文字とアイコンの大きさ・読み上げの持ち方を共有する
import { VisuallyHidden } from "@mantine/core";

import { Icon, type IconName } from "@/shared/components/icon";

import classes from "./outline-badge.module.css";

type OutlineBadgeProps = {
  /** 札の意味を伝える文字。`text` と `iconOnly` を指定しない場合は画面にも出す */
  label: string;
  icon?: IconName;
  /** 読み上げと違う画面の文字 */
  text?: string;
  /** 画面にアイコンのみを出すか */
  iconOnly?: boolean;
  shape?: "square" | "pill" | "plain";
  size?: "sm" | "md";
  /** ツールチップの文字。省くと、`label` を画面に出さない場合のみ `label` にする */
  title?: string;
  /** 色・太さ・書体と CSS カスタムプロパティを指定するクラス */
  className?: string;
  /** 札の要素へそのまま付ける `data-*` 属性 */
  dataAttributes?: Readonly<Record<`data-${string}`, string | undefined>>;
};

export const OutlineBadge = ({ label, icon, text, iconOnly = false, shape = "square", size = "sm", title, className, dataAttributes }: OutlineBadgeProps) => {
  const shown = iconOnly ? undefined : text;
  const labelHidden = iconOnly || text !== undefined;
  return (
    <span {...dataAttributes} title={title ?? (labelHidden ? label : undefined)} data-shape={shape} data-size={size} data-icon-only={iconOnly || undefined} className={`${classes.badge} ${className ?? ""}`}>
      {icon === undefined ? null : <Icon name={icon} className={classes.icon} />}
      {shown === undefined ? null : <span aria-hidden="true">{shown}</span>}
      {labelHidden ? <VisuallyHidden>{label}</VisuallyHidden> : label}
    </span>
  );
};
