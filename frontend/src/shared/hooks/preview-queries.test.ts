import { QueryClient } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { externalCommitCheckQuery, includesQuery, invalidatePreview, previewQueries } from "@/shared/hooks/preview-queries";
import { server } from "@/testing/msw/server";

const KEYS = [["/api/records"], ["/api/comments"], ["/api/edits"], ["/api/threads"]];

describe("previewQueries", () => {
  // 4 つを返却する（正常系）
  test("preview_queries", () => {
    expect(previewQueries().map((query) => query.queryKey)).toEqual(KEYS);
  });
});

describe("invalidatePreview", () => {
  // 4 つとローカルルールと取り込み先と直コミットの可否を再読み込みする（正常系）
  test("invalidate_preview", async () => {
    // 準備
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    // 実行
    await invalidatePreview(queryClient);
    // 検証
    expect(invalidate.mock.calls.map(([filters]) => filters?.queryKey)).toEqual([...KEYS, ["/api/local-rule"], ["includes"], ["external-commit-check"]]);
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

  // 直コミットの可否の query も再読み込みする（正常系）
  test("invalidate_preview_when_external_commit_check", async () => {
    // 準備
    server.use(http.get("*/api/external-docs/:id/commit-check", () => HttpResponse.json({ uncommittable: null })));
    const queryClient = new QueryClient();
    const queries = [externalCommitCheckQuery("A-1"), externalCommitCheckQuery("A-2")];
    await Promise.all(queries.map((query) => queryClient.query(query)));
    // 実行
    await invalidatePreview(queryClient);
    // 検証
    expect(queries.map((query) => queryClient.getQueryState(query.queryKey)?.isInvalidated)).toEqual([true, true]);
  });
});

describe("externalCommitCheckQuery", () => {
  // queryKey と取得の結果（正常系）
  test("external_commit_check_query", async () => {
    // 準備
    server.use(http.get("*/api/external-docs/A-1/commit-check", () => HttpResponse.json({ uncommittable: "r" })));
    const queryClient = new QueryClient();
    const options = externalCommitCheckQuery("A-1");
    // 実行
    const result = await queryClient.query(options);
    // 検証
    expect(options.queryKey).toEqual(["external-commit-check", "A-1"]);
    expect(result.data).toEqual({ uncommittable: "r" });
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
