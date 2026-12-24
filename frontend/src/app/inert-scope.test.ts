import { describe, expect, test } from "vitest";

import { type InertScope, inertScopeOf } from "@/app/inert-scope";

/** 真の区画の名前を並べる */
const inertNames = (scope: InertScope): string[] => Object.entries(scope).filter(([, inert]) => inert).map(([name]) => name).sort();

describe("inertScopeOf", () => {
  // 左のパネルの後ろの区画を返却する（正常系）
  test.each([
    { name: "wide", narrow: false, raised: false, expected: ["right", "screen"] },
    { name: "wide_raised", narrow: false, raised: true, expected: ["screen"] },
    { name: "narrow", narrow: true, raised: false, expected: ["right", "screen", "topbar"] },
    { name: "narrow_raised", narrow: true, raised: true, expected: ["left", "screen", "topbar"] },
  ])("inert_scope_of_when_left ($name)", ({ narrow, raised, expected }) => {
    // 実行
    const scope = inertScopeOf({ narrow, left: "open", drawer: false, right: true, raised });
    // 検証
    expect(inertNames(scope)).toEqual(expected);
  });

  // ピン止めの間は、幅 901px 以上ではどこも対象にしない（正常系）
  test.each([
    { name: "wide", narrow: false, expected: [] },
    { name: "narrow", narrow: true, expected: ["right", "screen", "topbar"] },
  ])("inert_scope_of_when_pinned ($name)", ({ narrow, expected }) => {
    // 実行
    const scope = inertScopeOf({ narrow, left: "pinned", drawer: false, right: true, raised: false });
    // 検証
    expect(inertNames(scope)).toEqual(expected);
  });

  // ドロワーの後ろの区画を返却する（正常系）
  test.each([
    { name: "wide", narrow: false, expected: ["right"] },
    { name: "narrow", narrow: true, expected: ["right", "topbar"] },
  ])("inert_scope_of_when_drawer ($name)", ({ narrow, expected }) => {
    // 実行
    const scope = inertScopeOf({ narrow, left: "none", drawer: true, right: true, raised: false });
    // 検証
    expect(inertNames(scope)).toEqual(expected);
  });

  // 右のパネルが無ければ、ドロワーが覆わないトップバーを対象にしない（正常系）
  test("inert_scope_of_when_drawer (narrow_without_right)", () => {
    // 実行
    const { topbar, screen, left } = inertScopeOf({ narrow: true, left: "none", drawer: true, right: false, raised: false });
    // 検証
    expect({ topbar, screen, left }).toEqual({ topbar: false, screen: false, left: false });
  });

  // 左のパネルもドロワーも開いていない場合は対象にしない（正常系）
  test.each([
    { narrow: false, right: false },
    { narrow: false, right: true },
    { narrow: true, right: false },
    { narrow: true, right: true },
  ])("inert_scope_of_when_closed (narrow: $narrow, right: $right)", ({ narrow, right }) => {
    // 実行
    const scope = inertScopeOf({ narrow, left: "none", drawer: false, right, raised: false });
    // 検証
    expect(inertNames(scope)).toEqual([]);
  });
});
