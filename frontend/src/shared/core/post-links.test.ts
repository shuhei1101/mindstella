import { describe, expect, test, vi } from "vitest";

import { linkThreadIds, postReferenceKey } from "@/shared/core/post-links";

describe("linkThreadIds", () => {
  // 記録にあるスレッド・書き込みの ID だけをボタンにする（正常系）
  test("link_thread_ids", () => {
    // 準備
    const root = document.createElement("div");
    const source = "TH-2 と TH-2-3 と TH-2-9 と TH-99";
    root.innerHTML = `<p>${source}</p>`;
    const onOpen = vi.fn();
    const threads = (id: string) => (id === "TH-2" ? { title: "トップバーの見直し", posts: ["TH-2-1", "TH-2-2", "TH-2-3"] } : null);
    // 実行
    linkThreadIds({ root, threads, onOpen });
    for (const button of root.querySelectorAll<HTMLButtonElement>("button")) button.click();
    // 検証
    expect([...root.querySelectorAll("button")].map((button) => button.textContent)).toEqual(["TH-2", "TH-2-3"]);
    expect(root.textContent).toBe(source);
    expect(onOpen.mock.calls).toEqual([
      [{ threadId: "TH-2", postId: null }],
      [{ threadId: "TH-2", postId: "TH-2-3" }],
    ]);
  });
});

describe("postReferenceKey", () => {
  /** 本文が指すもの（項目のタイトル・まとまりの説明・TH-1 の書き込み） */
  type Records = { titles: Record<string, string>; changeSets: Record<string, string>; posts: string[] };
  const RECORDS: Records = { titles: { "D-1": "保存先" }, changeSets: { "C-1": "1 回目", "C-2": "2 回目" }, posts: ["TH-1-1", "TH-1-2"] };
  const keyOf = ({ titles, changeSets, posts }: Records): string =>
    postReferenceKey({
      body: "D-1 と TH-1-2 と [まとまり](#diff=C-1) と [次のまとまり](#diff=C%2D2) を確認",
      titles: (id) => titles[id] ?? null,
      changeSets: (id) => changeSets[id] ?? null,
      threads: (id) => (id === "TH-1" ? { title: "スレッド", posts } : null),
    });

  // 本文が指すものの有無と、まとまりの説明のみで変わる（正常系）
  test.each([
    { name: "title_changed", patch: { titles: { "D-1": "変えた後" } }, same: true },
    { name: "unrelated_added", patch: { titles: { "D-1": "保存先", "D-9": "別の項目" } }, same: true },
    { name: "item_removed", patch: { titles: {} }, same: false },
    { name: "post_removed", patch: { posts: ["TH-1-1"] }, same: false },
    { name: "summary_changed", patch: { changeSets: { "C-1": "変えた後", "C-2": "2 回目" } }, same: false },
    { name: "encoded_summary_changed", patch: { changeSets: { "C-1": "1 回目", "C-2": "変えた後" } }, same: false },
    { name: "change_set_removed", patch: { changeSets: {} }, same: false },
  ])("post_reference_key ($name)", ({ patch, same }) => {
    // 実行
    const key = keyOf({ ...RECORDS, ...patch });
    // 検証
    expect(key === keyOf(RECORDS)).toBe(same);
  });
});
