import { describe, expect, test } from "vitest";

import { ICONS } from "@/shared/components/icon";
import { KIND_SPECS, KIND_VALUES, TASK_TYPES, kindOfId, loadKinds, relationTypesOf, statusWith, statusesOf, statusesWith } from "@/shared/core/kinds";
import { statusMarkMarkup } from "@/shared/core/status-marks";

import kindsSource from "../../../../plugins/mindstella/skills/mindmap/kinds.json";
import tasksSchema from "../../../../plugins/mindstella/skills/mindmap/schemas/tasks.schema.json";

describe("loadKinds", () => {
  // 同梱の kinds.json を読み込める（正常系）
  test("load_kinds", () => {
    // 実行
    const specs = loadKinds(kindsSource);
    // 検証
    expect(Object.keys(specs)).toEqual([...KIND_VALUES]);
    expect(specs.decisions.prefix).toBe("D");
    expect(specs.docs.view.exportable).toBe(true);
  });

  // 並びが違えば止める（異常系）
  test("load_kinds_when_order_differs", () => {
    // 準備
    const [decisions, tasks, ...rest] = kindsSource.kinds;
    const source = { kinds: [tasks, decisions, ...rest] };
    // 実行・検証
    expect(() => loadKinds(source)).toThrow("kinds[].kind");
  });

  // アイコンが部品にある（正常系）
  test("kind_icons_exist", () => {
    // 実行
    const icons = KIND_VALUES.map((kind) => KIND_SPECS[kind].view.icon);
    // 検証
    expect(icons.filter((icon) => !(icon in ICONS))).toEqual([]);
  });

  // 全ての状態にマーカーがある（正常系）
  test("status_marks_cover_statuses", () => {
    // 実行
    const statuses = KIND_VALUES.flatMap((kind) => KIND_SPECS[kind].statuses.map((status) => status.name));
    // 検証
    expect(statuses.filter((status) => statusMarkMarkup(status) === null)).toEqual([]);
  });

  // タスクの種類の選択肢がスキーマと同じ（正常系）
  test("task_types_match_schema", () => {
    // 実行・検証
    expect([...TASK_TYPES]).toEqual(tasksSchema.$defs.item.properties.task_type.enum);
  });
});

describe("kindOfId", () => {
  // 頭の文字から求める（正常系）
  test.each([
    { id: "D-1", expected: "decisions" },
    { id: "A-3", expected: "docs" },
    { id: "X-1", expected: null },
  ])("kind_of_id $id", ({ id, expected }) => {
    // 実行
    const kind = kindOfId(id);
    // 検証
    expect(kind).toBe(expected);
  });
});

describe("statusesOf", () => {
  // 並びのまま返却する（正常系）
  test.each([
    { kind: "docs" as const, expected: ["下書き", "確認中", "完成"] },
    { kind: "notes" as const, expected: [] },
  ])("statuses_of $kind", ({ kind, expected }) => {
    // 実行
    const statuses = statusesOf(kind);
    // 検証
    expect(statuses).toEqual(expected);
  });
});

describe("statusesWith", () => {
  // 役割で絞る（正常系）
  test("statuses_with", () => {
    // 実行
    const statuses = statusesWith({ kind: "decisions", role: "choosable" });
    // 検証
    expect(statuses).toEqual(["要見直し", "未決定"]);
  });
});

describe("statusWith", () => {
  // 役割を持つ 1 つの状態を返却する（正常系）
  test("status_with", () => {
    // 実行
    const status = statusWith({ kind: "decisions", role: "adopted" });
    // 検証
    expect(status).toBe("決定済み");
  });

  // 1 つに決定しなければ止める（異常系）
  test("status_with_when_not_unique", () => {
    // 実行・検証
    expect(() => statusWith({ kind: "notes", role: "initial" })).toThrow();
  });
});

describe("relationTypesOf", () => {
  // relations に see_also を追加する（正常系）
  test.each([
    { kind: "decisions" as const, expected: ["depends_on", "parent", "see_also"] },
    { kind: "tasks" as const, expected: ["for", "depends_on", "see_also"] },
    { kind: "notes" as const, expected: ["see_also"] },
  ])("relation_types_of $kind", ({ kind, expected }) => {
    // 実行
    const types = relationTypesOf(kind);
    // 検証
    expect(types).toEqual(expected);
  });
});
