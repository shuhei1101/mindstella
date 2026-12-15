// 外部の資料の詳細の欄。配信元・ブランチ・パスと、AI が修正できない理由・本文を取得できなかったときの文言を並べる
import { ExternalDocBadge } from "@/shared/components/external-doc-badge";
import { Button } from "@/shared/components/ui/button";
import type { ExternalDoc, ExternalDocState } from "@/shared/core/records";

const MISSING_TEXT = "配信元のブランチにこの文書がありません。本文を表示できません。";
const NO_BODY_TEXT = "配信元で本文を変換できませんでした。配信元の変換のスクリプトを修正すると表示できます。";
const NO_BODY_WITHOUT_ERROR_TEXT = "配信元からこの文書の本文を取得できませんでした。配信元の設定で、この文書の種類の変換を確認してください。";
const UNREACHABLE_TEXT = "配信元につながらないため、本文を表示できません。配信元のサーバーが動いているか確認して、再試行してください。";

/** 本文を表示できない状態の文言 */
const failedTextOf = (state: ExternalDocState): string => {
  if (state.status === "missing") return MISSING_TEXT;
  if (state.status === "no_body") return state.conversion_error == null ? NO_BODY_WITHOUT_ERROR_TEXT : NO_BODY_TEXT;
  return UNREACHABLE_TEXT;
};

type ExternalDocInfoProps = {
  external: ExternalDoc;
  /** 記録の取得の external_docs のこの資料の状態（無ければ札とパスだけを出す） */
  state?: ExternalDocState;
  /** 記録を取得し直す（配信元につながらなかったとき） */
  onRetry: () => void;
};

export const ExternalDocInfo = ({ external, state, onRetry }: ExternalDocInfoProps) => {
  const failed = state === undefined || state.status === "ok" ? null : state;
  const conversionError = failed?.status === "no_body" ? (failed.conversion_error ?? null) : null;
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
          <span>{failedTextOf(failed)}</span>
          {conversionError === null ? null : (
            <pre className="m-0 max-h-48 w-full overflow-auto font-mono text-xs break-all whitespace-pre-wrap text-muted-foreground">{conversionError}</pre>
          )}
          {failed.status === "unreachable" ? (
            <Button variant="outline" onClick={onRetry}>
              再試行
            </Button>
          ) : null}
        </div>
      )}
    </div>
  );
};
