// 外部の資料の札。色だけに頼らず「外部」の文字と、配信元・ブランチの文字で伝える
import { Icon } from "@/shared/components/icon";
import type { ExternalDoc } from "@/shared/core/records";
import { cn } from "@/shared/lib/cn";

export type ExternalDocBadgeProps = {
  external: ExternalDoc;
  /** 詳細パネルの大きさ（一覧のカード・表の行は小さい文字） */
  large?: boolean;
  /** 配信元・ブランチを折り返して全文を出す（詳細の欄）。一覧のカード・表の行は省略記号で切り、全文をツールチップに出す */
  wrap?: boolean;
};

/** 配信元とブランチの文字（`ext / develop`） */
export const externalSourceText = (external: ExternalDoc): string => `${external.source} / ${external.ref}`;

export const ExternalDocBadge = ({ external, large = false, wrap = false }: ExternalDocBadgeProps) => (
  <span title={`外部の資料: ${externalSourceText(external)} / ${external.path}`} className={cn("inline-flex max-w-full min-w-0 gap-1 text-muted-foreground", wrap ? "items-start" : "items-center", large ? "text-small" : "text-xs")}>
    <span className="inline-flex flex-none items-center gap-0.5 rounded-control border border-border px-1 text-foreground">
      <Icon name="link" className="size-3" />
      外部
    </span>
    <span className={cn("min-w-0 font-mono", wrap ? "wrap-anywhere" : "truncate")}>{externalSourceText(external)}</span>
  </span>
);
