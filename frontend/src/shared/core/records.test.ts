import { describe, expect, test } from "vitest";

import { bodyFormatOf, bodyTextOf, buildIndex, compareIds, docFormatOf, locationLabel, markedBodyOf, relatedItems, type ExternalDocState, type Item, type Location, type MindmapData } from "@/shared/core/records";

const data = {
  decisions: [
    { id: "D-1", title: "前提", status: "決定済み" },
    { id: "D-2", title: "後続", status: "未決定", related: [{ to: "D-1", type: "depends_on" }] },
  ],
  tasks: [],
  research: [],
  docs: [],
  terms: [],
  notes: [],
  logs: [],
  derived: { ready: [] },
} as unknown as MindmapData;

describe("buildIndex", () => {
  // 項目と逆向きを引ける（正常系）
  test("build_index", () => {
    // 実行
    const index = buildIndex(data);
    // 検証
    expect(index.byId.get("D-1")?.item.title).toBe("前提");
    expect(index.referencedBy.get("D-1")).toEqual(["D-2"]);
  });
});

describe("relatedItems", () => {
  // 前提と後続を返却する（正常系）
  test("related_items", () => {
    // 準備
    const index = buildIndex(data);
    // 実行・検証
    expect(relatedItems({ id: "D-2", index }).prerequisites).toEqual(["D-1"]);
    expect(relatedItems({ id: "D-1", index }).successors).toEqual(["D-2"]);
  });
});

describe("compareIds", () => {
  // 数で比べる（正常系）
  test("compare_ids", () => {
    expect(compareIds("D-2", "D-10")).toBeLessThan(0);
  });
});

describe("bodyFormatOf", () => {
  // 拡張子で分ける（正常系）
  test("body_format_of", () => {
    expect(bodyFormatOf("docs/A-1.html")).toBe("html");
  });
});

describe("locationLabel", () => {
  // 本文と値の名前（正常系）
  test.each<{ name: string; loc: Location; label: string }>([
    { name: "body", loc: { kind: "body", quote: "文", prefix: "", suffix: "" }, label: "本文" },
    { name: "title", loc: { kind: "value", key: "title", quote: "文", prefix: "", suffix: "" }, label: "タイトル" },
    { name: "option", loc: { kind: "value", key: "options[B].cons", quote: "文", prefix: "", suffix: "" }, label: "案 B のデメリット" },
  ])("location_label: $name", ({ loc, label }) => {
    // 実行・検証
    expect(locationLabel(loc)).toBe(label);
  });
});

/** 本文の資料 A-1 と、ext の develop を指す外部の資料 A-2 を持つ記録 */
const EXTERNAL_DATA = {
  ...data,
  bodies: { "../docs/A-1.html": "<p>ワークスペースの本文</p>" },
  marked_bodies: { "../docs/A-1.html": '<p data-line="1" data-line-end="1">ワークスペースの本文</p>' },
  external_docs: {
    "A-2": { status: "ok", missing: null, body: "<p>配信元の本文</p>", marked_body: '<p data-line="1" data-line-end="1">配信元の本文</p>' },
    "A-3": { status: "unreachable", missing: null, body: null, marked_body: null },
  },
} as unknown as MindmapData;

/** ワークスペースの資料 A-1 */
const BODY_DOC: Item = { id: "A-1", title: "資料", body: "../docs/A-1.html", created: "2026-11-01", updated: "2026-11-01" };

/** 外部の資料を作る */
const externalDoc = ({ id, path }: { id: string; path: string }): Item => ({ id, title: "外部の資料", created: "2026-11-01", updated: "2026-11-01", external: { source: "ext", ref: "develop", path } });

/** 変換で表示する外部の資料の取得した状態 */
const CONVERTED_STATE: ExternalDocState = { status: "ok", missing: null, body: "# プロンプト", marked_body: null, body_format: "converted", conversion_error: null };

/** 本文も変換の結果も持たない外部の資料の取得した状態 */
const NO_BODY_STATE: ExternalDocState = { status: "no_body", missing: null, body: null, marked_body: null, body_format: null, conversion_error: "exit 1" };

describe("docFormatOf", () => {
  // 外部の資料は取得した本文の形式、無ければ配信元のパスで形式を決める（正常系）
  test.each<{ name: string; item: Item; state: ExternalDocState | undefined; expected: "md" | "html" | null }>([
    { name: "body", item: BODY_DOC, state: undefined, expected: "html" },
    { name: "external_html", item: externalDoc({ id: "A-2", path: "docs/s.html" }), state: undefined, expected: "html" },
    { name: "external_md", item: externalDoc({ id: "A-2", path: "docs/s.mark.md" }), state: undefined, expected: "md" },
    { name: "external_converted", item: externalDoc({ id: "A-2", path: "content/prompts/p1.yaml" }), state: CONVERTED_STATE, expected: "md" },
    { name: "external_no_body", item: externalDoc({ id: "A-2", path: "content/prompts/p1.yaml" }), state: NO_BODY_STATE, expected: null },
  ])("doc_format_of ($name)", ({ item, state, expected }) => {
    // 実行・検証
    expect(docFormatOf({ item, state })).toBe(expected);
  });
});

describe("bodyTextOf", () => {
  // 外部の資料は取得した本文を返却する（正常系）
  test.each([
    { name: "body", data: EXTERNAL_DATA, item: BODY_DOC, expected: "<p>ワークスペースの本文</p>" },
    { name: "external_ok", data: EXTERNAL_DATA, item: externalDoc({ id: "A-2", path: "docs/s.html" }), expected: "<p>配信元の本文</p>" },
    { name: "external_unreachable", data: EXTERNAL_DATA, item: externalDoc({ id: "A-3", path: "docs/s.html" }), expected: undefined },
    { name: "without_external_docs", data, item: externalDoc({ id: "A-2", path: "docs/s.html" }), expected: undefined },
  ])("body_text_of ($name)", ({ data: records, item, expected }) => {
    // 実行・検証
    expect(bodyTextOf({ data: records, item })).toBe(expected);
  });
});

describe("markedBodyOf", () => {
  // 外部の資料は取得したマーカー付きの本文を返却する（正常系）
  test.each([
    { name: "body", item: BODY_DOC, expected: '<p data-line="1" data-line-end="1">ワークスペースの本文</p>' },
    { name: "external", item: externalDoc({ id: "A-2", path: "docs/s.html" }), expected: '<p data-line="1" data-line-end="1">配信元の本文</p>' },
  ])("marked_body_of ($name)", ({ item, expected }) => {
    // 実行・検証
    expect(markedBodyOf({ data: EXTERNAL_DATA, item })).toBe(expected);
  });
});
