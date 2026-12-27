import { screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { stubRecords } from "@/testing/msw/fixtures";
import { renderRoute } from "@/testing/render";

// ボードは mdmark の `<mdmark-view>` で描く
vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

describe("DecisionsScreen", () => {
  // 既定はボード（正常系）
  test("decisions_screen", async () => {
    // 実行
    renderRoute("/?tab=decisions");
    // 検証
    expect(await screen.findByRole("heading", { level: 2, name: /未決定/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "ボード", pressed: true })).toBeInTheDocument();
  });

  // 表で開く（正常系）
  test("decisions_screen_when_table", async () => {
    // 実行
    renderRoute("/?tab=decisions&view=table");
    // 検証
    expect(await screen.findByRole("cell", { name: "D-1の題" })).toBeInTheDocument();
  });

  // 削除した項目のバー（正常系）
  test("decisions_screen_when_diff", async () => {
    // 準備
    stubRecords({ changes: { last_seq: 2, sets: [{ id: "V-2", at: "2026-11-02T00:00:00+00:00", summary: "2 回目", until_seq: 2, added: [], changed: [], removed: [{ id: "D-9", kind: "decisions", title: "消した検討事項" }] }], pending: { added: [], changed: [] } } });
    // 実行
    renderRoute("/?tab=decisions&diff=V-2");
    // 検証
    expect(await screen.findByText("消した検討事項")).toBeInTheDocument();
  });

  // ボードの列をページに分ける（正常系）
  test("decisions_screen_when_paged", async () => {
    // 準備
    stubRecords({ decisions: Array.from({ length: 51 }, (_, at) => ({ id: `D-${String(at + 1)}`, title: `${String(at + 1)} 件目の題`, status: "決定済み" })) });
    // 実行
    renderRoute(`/?tab=decisions&sort=id&f.status=${encodeURIComponent("決定済み")}&page.${encodeURIComponent("決定済み")}=2`);
    // 検証
    const column = await screen.findByRole("region", { name: "決定済み" });
    expect(await within(column).findByText("51 件目の題")).toBeInTheDocument();
    expect(column.querySelectorAll(".mdmark-view-card")).toHaveLength(1);
    expect(await within(column).findByRole("navigation", { name: "決定済みの列のページ" })).toBeInTheDocument();
  });
});
