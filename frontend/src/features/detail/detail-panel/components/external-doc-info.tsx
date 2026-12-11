// 外部の資料の詳細の欄。配信元・ブランチ・パスと、AI が修正できない理由・本文を取得できなかったときの文言を並べる
import { ExternalDocBadge } from "@/shared/components/external-doc-badge";
import { Button } from "@/shared/components/ui/button";
import type { ExternalDoc } from "@/shared/core/records";

const MISSING_TEXT = "配信元のブランチにこの文書がありません。本文を表示できません。";
const UNREACHABLE_TEXT = "配信元につながらないため、本文を表示できません。配信元のサーバーが動いているか確認して、再試行してください。";

export type ExternalDocInfoProps = {
  external: ExternalDoc;
  /** 本文を再取得する（配信元につながらなかったとき） */
  onRetry: () => void;
};

export const ExternalDocInfo = ({ external, onRetry }: ExternalDocInfoProps) => (
  <div data-key="external" className="flex flex-col gap-1">
    <ExternalDocBadge external={external} large wrap />
    <span className="font-mono text-xs break-all text-muted-foreground">{external.path}</span>
    {external.uncommittable === undefined ? null : (
      <p role="note" className="m-0 text-small text-muted-foreground">
        AI はこの資料を修正できません。{external.uncommittable}
      </p>
    )}
    {external.error === undefined ? null : (
      <div role="alert" className="flex flex-wrap items-center gap-2 rounded-card border border-border p-2 text-small">
        <span>{external.error === "missing" ? MISSING_TEXT : UNREACHABLE_TEXT}</span>
        {external.error === "unreachable" ? (
          <Button variant="outline" onClick={onRetry}>
            再試行
          </Button>
        ) : null}
      </div>
    )}
  </div>
);
