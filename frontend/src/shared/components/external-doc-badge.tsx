// 外部の資料の札。色だけに頼らず「外部」の文字と、配信元・ブランチの文字で伝える
import { OutlineBadge } from "@/shared/components/outline-badge";
import type { ExternalDoc } from "@/shared/core/records";

import classes from "./external-doc-badge.module.css";

type ExternalDocBadgeProps = {
  external: ExternalDoc;
  /** 詳細パネルの大きさ（一覧のカード・表の行は小さい文字） */
  large?: boolean;
  /** 配信元・ブランチを折り返して全文を出す（詳細の欄）。一覧のカード・表の行は省略記号で切り、全文をツールチップに出す */
  wrap?: boolean | undefined;
};

/** 配信元とブランチの文字（`ext / develop`） */
export const externalSourceText = (external: ExternalDoc): string => `${external.source} / ${external.ref}`;

export const ExternalDocBadge = ({ external, large = false, wrap = false }: ExternalDocBadgeProps) => (
  <span title={`外部の資料: ${externalSourceText(external)} / ${external.path}`} data-wrap={wrap || undefined} data-large={large || undefined} className={classes.badge}>
    <OutlineBadge label="外部" icon="link" size={large ? "md" : "sm"} className={classes.label} />
    <span className={classes.source}>{externalSourceText(external)}</span>
  </span>
);
