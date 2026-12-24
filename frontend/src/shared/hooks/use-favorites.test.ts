import { act, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";

import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import { useFavorites, useLegacyFavoritesMigration } from "@/shared/hooks/use-favorites";
import { clearFavoriteNotice, useFavoriteNotice } from "@/shared/stores/favorite-notice-store";
import { readPrefs } from "@/shared/stores/prefs-store";
import { PREFS_KEY } from "@/shared/stores/theme-store";
import { stubRecords } from "@/testing/msw/fixtures";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";
import { renderPreviewHook } from "@/testing/render";

afterEach(() => {
  document.body.querySelector("#mindmap-data")?.remove();
  resetEmbeddedDataForTest();
  act(() => {
    clearFavoriteNotice();
  });
});

/** 資料 A-1〜A-3 を持つ記録 */
const DOCS = [
  { id: "A-1", title: "A-1の題", status: "確認中" },
  { id: "A-2", title: "A-2の題", status: "確認中" },
  { id: "A-3", title: "A-3の題", status: "確認中" },
];

/** 送信された登録・解除の本文を記録し、応答の favorites を返却する handler を差し込む */
const recordPosts = (respond: (body: { id: string; favorite: boolean }) => Response): { id: string; favorite: boolean }[] => {
  const posts: { id: string; favorite: boolean }[] = [];
  server.use(
    http.post("*/api/favorites", async ({ request }) => {
      const body = (await request.json()) as { id: string; favorite: boolean };
      posts.push(body);
      return respond(body);
    }),
  );
  return posts;
};

/** problem+json の失敗の応答 */
const problem = ({ status, detail }: { status: number; detail: string }): Response => HttpResponse.json({ type: "about:blank", title: "Error", status, detail }, { status, headers: { "Content-Type": "application/problem+json" } });

describe("useFavorites", () => {
  // 記録のお気に入りと端末の上書き（正常系）
  test.each([
    { favorites: [], stored: {}, ids: [], first: true, only: false },
    { favorites: ["D-1"], stored: { favoritesFirst: false, favoritesOnly: true }, ids: ["D-1"], first: false, only: true },
  ])("use_favorites $favorites", async ({ favorites, stored, ids, first, only }) => {
    // 準備
    stubRecords({ favorites });
    localStorage.setItem(PREFS_KEY, JSON.stringify(stored));
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: useFavorites });
    // 検証
    await waitFor(() => { expect([...(result.current?.ids ?? [])]).toEqual(ids); });
    expect(result.current?.first).toBe(first);
    expect(result.current?.only).toBe(only);
    expect(result.current?.disabled).toBe(false);
  });

  // 押した時点で切り替え、応答で描き直す（正常系）
  test("use_favorites_when_toggle", async () => {
    // 準備
    stubRecords({ favorites: ["D-1"] });
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const posts: unknown[] = [];
    server.use(http.post("*/api/favorites", async ({ request }) => {
      posts.push(await request.json());
      await gate;
      return HttpResponse.json({ favorites: ["D-1", "D-2"] });
    }));
    const { result } = await renderPreviewHook({ path: "/", useHook: useFavorites });
    await waitFor(() => { expect([...(result.current?.ids ?? [])]).toEqual(["D-1"]); });
    // 実行
    act(() => { result.current?.toggle("D-2"); });
    // 検証
    await waitFor(() => { expect(posts).toEqual([{ id: "D-2", favorite: true }]); });
    expect([...(result.current?.ids ?? [])]).toEqual(["D-1", "D-2"]);
    act(() => { release(); });
    await waitFor(() => { expect([...(result.current?.ids ?? [])]).toEqual(["D-1", "D-2"]); });
  });

  // 失敗したら戻して通知する（異常系）
  test("use_favorites_when_toggle_failed", async () => {
    // 準備
    stubRecords({ favorites: ["D-1"] });
    recordPosts(() => problem({ status: 500, detail: "書き込めません" }));
    const { result } = await renderPreviewHook({ path: "/", useHook: () => ({ favorites: useFavorites(), notice: useFavoriteNotice() }) });
    await waitFor(() => { expect([...(result.current?.favorites.ids ?? [])]).toEqual(["D-1"]); });
    // 実行
    act(() => { result.current?.favorites.toggle("D-1"); });
    // 検証
    await waitFor(() => { expect(result.current?.notice?.text).toBe("お気に入りを変更できませんでした。書き込めません"); });
    expect([...(result.current?.favorites.ids ?? [])]).toEqual(["D-1"]);
  });

  // 配る書き出しでは押せない（正常系）
  test("use_favorites_when_embedded", async () => {
    // 準備
    const data = document.createElement("script");
    data.type = "application/json";
    data.id = "mindmap-data";
    data.textContent = JSON.stringify({ ...RECORDS, favorites: ["D-1"] });
    document.body.append(data);
    resetEmbeddedDataForTest();
    const posts = recordPosts(() => HttpResponse.json({ favorites: [] }));
    const { result } = await renderPreviewHook({ path: "/", useHook: useFavorites });
    await waitFor(() => { expect([...(result.current?.ids ?? [])]).toEqual(["D-1"]); });
    // 実行
    act(() => { result.current?.toggle("D-1"); });
    // 検証
    expect(result.current?.disabled).toBe(true);
    expect([...(result.current?.ids ?? [])]).toEqual(["D-1"]);
    expect(posts).toEqual([]);
  });

  // 絞り込みの上書きを削除する（正常系）
  test("use_favorites_when_clear_only", async () => {
    // 準備
    localStorage.setItem(PREFS_KEY, JSON.stringify({ minimap: false, favoritesOnly: true }));
    const { result } = await renderPreviewHook({ path: "/", useHook: useFavorites });
    // 実行
    act(() => { result.current?.clearOnly(); });
    // 検証
    expect(readPrefs().favoritesOnly).toBeNull();
    expect(readPrefs().minimap).toBe(false);
  });
});

describe("useLegacyFavoritesMigration", () => {
  // 記録にある ID だけを移し、端末の値を削除する（正常系）
  test.each([
    { legacy: ["A-3", "A-9"], expected: [{ id: "A-3", favorite: true }] },
    { legacy: ["A-9"], expected: [] },
  ])("use_legacy_favorites_migration $legacy", async ({ legacy, expected }) => {
    // 準備
    stubRecords({ docs: DOCS, favorites: [] });
    localStorage.setItem(PREFS_KEY, JSON.stringify({ favorites: legacy }));
    const posts = recordPosts((body) => HttpResponse.json({ favorites: [body.id] }));
    // 実行
    await renderPreviewHook({ path: "/", useHook: () => { useLegacyFavoritesMigration(); return null; } });
    // 検証
    await waitFor(() => { expect(readPrefs().favorites).toBeUndefined(); });
    expect(posts).toEqual(expected);
  });

  // 失敗したら端末の値を残す（異常系）
  test("use_legacy_favorites_migration_when_failed", async () => {
    // 準備
    stubRecords({ docs: DOCS, favorites: [] });
    localStorage.setItem(PREFS_KEY, JSON.stringify({ favorites: ["A-2", "A-3"] }));
    const posts = recordPosts(() => problem({ status: 500, detail: "書き込めません" }));
    // 実行
    const { result } = await renderPreviewHook({ path: "/", useHook: () => { useLegacyFavoritesMigration(); return useFavoriteNotice(); } });
    // 検証
    await waitFor(() => { expect(posts).toEqual([{ id: "A-2", favorite: true }]); });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(posts).toHaveLength(1);
    expect(readPrefs().favorites).toEqual(["A-2", "A-3"]);
    expect(result.current).toBeNull();
  });
});
