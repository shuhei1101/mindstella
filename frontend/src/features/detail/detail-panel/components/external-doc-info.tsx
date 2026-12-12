// 外部の資料の詳細の欄。配信元・ブランチ・パスと、AI が修正できない理由・本文を取得できなかったときの文言を並べる
import { ExternalDocBadge } from "@/shared/components/external-doc-badge";
import { Button } from "@/shared/components/ui/button";
import type { ExternalDoc, ExternalDocState } from "@/shared/core/records";

const MISSING_TEXT = "配信元のブランチにこの文書がありません。本文を表示できません。";
const NO_BODY_TEXT = "配信元で本文を変換できませんでした。配信元の変換のスクリプトを修正すると表示できます。";
const UNREACHABLE_TEXT = "配信元につながらないため、本文を表示できません。配信元のサーバーが動いているか確認して、再試行してください。";

type ExternalDocInfoProps = {
  external: ExternalDoc;
  /** 記録の取得の external_docs のこの資料の状態（無ければ札とパスだけを出す） */
  state?: ExternalDocState;
  /** 記録を取得し直す（配信元につながらなかったとき） */
  onRetry: () => void;
};

export const ExternalDocInfo = ({ external, state, onRetry }: ExternalDocInfoProps) => {
  const failed = state === undefined || state.status === "ok" ? null : state.status;
  return (
    <div data-key="external" className="flex flex-col gap-1">
      <ExternalDocBadge external={external} large wrap />
      <span className="font-mono text-xs break-all text-muted-foreground">{external.path}</span>
      {state?.uncommittable == null ? null : (
        <p role="note" className="m-0 text-small text-muted-foreground">
          AI はこの資料を修正できません。{state.uncommittable}
        </p>
      )}
      {failed === null ? null : (
        <div role="alert" className="flex flex-wrap items-center gap-2 rounded-card border border-border p-2 text-small">
          <span>{failed === "missing" ? MISSING_TEXT : failed === "no_body" ? NO_BODY_TEXT : UNREACHABLE_TEXT}</span>
          {failed === "no_body" && state?.conversion_error != null ? (
            <pre className="m-0 w-full overflow-x-auto font-mono text-xs break-all whitespace-pre-wrap text-muted-foreground">{state.conversion_error}</pre>
          ) : null}
          {failed === "unreachable" ? (
            <Button variant="outline" onClick={onRetry}>
              再試行
            </Button>
          ) : null}
        </div>
      )}
    </div>
  );
};
