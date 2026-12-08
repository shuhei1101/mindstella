import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { LocalRulePanel } from "@/features/settings/local-rule/local-rule-panel";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter } from "@/testing/render";

// 本文は mdmark の配布物で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n";

describe("LocalRulePanel", () => {
  // CLAUDE.md の本文を描き、見出しへフォーカスを移す（正常系）
  test("local_rule_panel", async () => {
    // 準備
    server.use(http.get("*/api/local-rule", () => HttpResponse.json({ content: R1 })));
    // 実行
    await renderInPreviewRouter("/", <LocalRulePanel onClose={vi.fn()} />);
    // 検証
    await waitFor(() => { expect(screen.getByRole("complementary", { name: "ローカルルール" })).toHaveTextContent("案は 3 つまで"); });
    expect(screen.getByRole("heading", { name: "CLAUDE.md" })).toHaveFocus();
  });

  // 読み込めなければ知らせを出す（異常系）
  test("local_rule_panel_when_failed", async () => {
    // 準備
    server.use(
      http.get("*/api/local-rule", () =>
        HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "CLAUDE.md を参照できません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } }),
      ),
    );
    // 実行
    await renderInPreviewRouter("/", <LocalRulePanel onClose={vi.fn()} />);
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent("CLAUDE.md を読み込めませんでした。");
    expect(screen.queryByRole("textbox", { name: "ローカルルールの本文" })).toBeNull();
  });

  // 閉じるボタンで onClose を呼ぶ（正常系）
  test("local_rule_panel_when_close", async () => {
    // 準備
    const onClose = vi.fn();
    await renderInPreviewRouter("/", <LocalRulePanel onClose={onClose} />);
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "ローカルルールを閉じる" }));
    // 検証
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
