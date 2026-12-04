import { describe, expect, test } from "vitest";

import { bodyFormatOf, buildIndex, compareIds, locationLabel, relatedItems, type Location, type MindmapData } from "@/shared/core/records";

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
