import { QueryClient } from "@tanstack/react-query";
import { describe, expect, test, vi } from "vitest";

import { includesQuery, invalidatePreview, previewQueries } from "@/shared/hooks/preview-queries";

const KEYS = [["/api/records"], ["/api/comments"], ["/api/edits"], ["/api/threads"]];

describe("previewQueries", () => {
  // 4 つを返却する（正常系）
  test("preview_queries", () => {
    expect(previewQueries().map((query) => query.queryKey)).toEqual(KEYS);
  });
});

describe("invalidatePreview", () => {
  // 4 つとローカルルールを再読み込みする（正常系）
  test("invalidate_preview", async () => {
    // 準備
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    await invalidatePreview(queryClient);
    // 検証
    expect(invalidate.mock.calls.map(([filters]) => filters?.queryKey)).toEqual([...KEYS, ["/api/local-rule"], ["includes"]]);
  });

  // 取り込み先の query も再読み込みする（正常系）
  test("invalidate_preview_when_includes", async () => {
    // 準備
    const queryClient = new QueryClient();
    const options = includesQuery({ markdown: '<!-- include: {"path": "../files/prompt.txt"} -->\n', docPath: "docs/A-1.mark.md", load: () => Promise.resolve("本文") });
    await queryClient.query(options);
    // 実行
    await invalidatePreview(queryClient);
    // 検証
    expect(queryClient.getQueryState(options.queryKey)?.isInvalidated).toBe(true);
  });
});

describe("includesQuery", () => {
  // queryKey と取得の結果（正常系）
  test("includes_query", async () => {
    // 準備
    const markdown = '<!-- include: {"path": "../files/prompt.txt"} -->\n';
    const queryClient = new QueryClient();
    const options = includesQuery({ markdown, docPath: "docs/A-1.mark.md", load: (path) => Promise.resolve(path === "files/prompt.txt" ? "本文" : null) });
    // 実行
    const result = await queryClient.query(options);
    // 検証
    expect(options.queryKey).toEqual(["includes", "docs/A-1.mark.md", markdown]);
    expect(result).toEqual({ "../files/prompt.txt": "本文" });
  });
});
