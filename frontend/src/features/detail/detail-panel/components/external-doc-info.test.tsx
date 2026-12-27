import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ExternalDocInfo } from "@/features/detail/detail-panel/components/external-doc-info";
import type { ExternalDoc, ExternalDocState } from "@/shared/core/records";

// ext の develop の docs/a.md を指す外部の文書
const EXTERNAL: ExternalDoc = { source: "ext", ref: "develop", path: "docs/a.md" };

/** 記録の取得の external_docs の 1 件を作る */
const stateOf = (patch: Partial<ExternalDocState>): ExternalDocState => ({ status: "ok", missing: null, body: "本文", marked_body: null, body_format: "markdown", conversion_error: null, ...patch });

describe("ExternalDocInfo", () => {
  // 状態ごとに理由と文言を出す（正常系）
  test.each([
    { name: "ok", state: stateOf({}), uncommittable: null, note: null, alert: null, pre: null, retry: false },
    { name: "uncommittable", state: stateOf({}), uncommittable: "r", note: "AI はこの資料を修正できません。r", alert: null, pre: null, retry: false },
    { name: "missing", state: stateOf({ status: "missing", missing: "doc", body: null, body_format: null }), uncommittable: null, note: null, alert: "配信元のブランチにこの文書がありません", pre: null, retry: false },
    {
      name: "no_body_conversion_error",
      state: stateOf({ status: "no_body", body: null, body_format: null, conversion_error: "e" }),
      uncommittable: null,
      note: null,
      alert: "配信元で本文を変換できませんでした。配信元の変換のスクリプトを修正すると表示できます。",
      pre: "e",
      retry: false,
    },
    {
      name: "no_body",
      state: stateOf({ status: "no_body", body: null, body_format: null }),
      uncommittable: null,
      note: null,
      alert: "配信元からこの文書の本文を取得できませんでした。配信元の設定で、この文書の種類の変換を確認してください。",
      pre: null,
      retry: false,
    },
    { name: "unreachable", state: stateOf({ status: "unreachable", body: null, body_format: null }), uncommittable: null, note: null, alert: "配信元につながらないため", pre: null, retry: true },
  ])("external_doc_info ($name)", async ({ state, uncommittable, note, alert, pre, retry }) => {
    // 準備
    const user = userEvent.setup();
    const onRetry = vi.fn<() => void>();
    render(<ExternalDocInfo external={EXTERNAL} state={state} uncommittable={uncommittable} onRetry={onRetry} />);
    const retryButton = screen.queryByRole("button", { name: "再試行" });
    // 実行（再試行のボタンがあれば押す）
    await (retryButton === null ? Promise.resolve() : user.click(retryButton));
    // 検証
    expect(screen.getByText("外部")).toBeInTheDocument();
    expect(screen.getByText("docs/a.md")).toBeInTheDocument();
    expect(screen.queryByRole("note")?.textContent ?? null).toBe(note);
    expect(screen.queryByRole("alert")?.textContent.includes(alert ?? "") ?? null).toBe(alert === null ? null : true);
    const reason = screen.queryByRole("region", { name: "変換の失敗の理由" });
    expect(document.querySelector("pre")?.textContent ?? null).toBe(pre);
    expect(reason?.textContent ?? null).toBe(pre);
    expect(reason?.getAttribute("tabindex") ?? null).toBe(pre === null ? null : "0");
    expect(retryButton !== null).toBe(retry);
    expect(onRetry).toHaveBeenCalledTimes(retry ? 1 : 0);
  });
});
