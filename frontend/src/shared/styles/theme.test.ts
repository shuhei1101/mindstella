import { DEFAULT_THEME, mergeMantineTheme } from "@mantine/core";
import { describe, expect, test } from "vitest";

import { cssVariablesResolver, theme } from "@/shared/styles/theme";

describe("cssVariablesResolver", () => {
  // ライトとダークで同じ名前の変数を持つ（正常系）
  test("css_variables_resolver", () => {
    // 準備
    const merged = mergeMantineTheme(DEFAULT_THEME, theme);
    // 実行
    const result = cssVariablesResolver(merged);
    // 検証
    expect(Object.keys(result.light).sort()).toEqual(Object.keys(result.dark).sort());
    for (const key of [...Object.keys(result.variables), ...Object.keys(result.light), ...Object.keys(result.dark)]) {
      expect(key.startsWith("--mantine-")).toBe(true);
    }
  });
});
