// Mantine のテーマ（frontend/src/shared/styles/theme.ts）が作る CSS 変数を、Stylelint の無い CSS 変数の判定に使用する CSS へ書き出す
import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { createServer } from "vite";

const OUT_DIR = fileURLToPath(new URL("../node_modules/.cache/mindstella/", import.meta.url));

// TypeScript のテーマを Vite で読み込む（CSS Modules と JSON の import も解決する）
const server = await createServer({ configFile: fileURLToPath(new URL("../vite.config.ts", import.meta.url)), server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
try {
  const { convertCssVariables, defaultCssVariablesResolver, DEFAULT_THEME, mergeMantineTheme } = await server.ssrLoadModule("@mantine/core");
  const { cssVariablesResolver, theme } = await server.ssrLoadModule("/src/shared/styles/theme.ts");
  const merged = mergeMantineTheme(DEFAULT_THEME, theme);
  const base = defaultCssVariablesResolver(merged);
  const custom = cssVariablesResolver(merged);
  const css = convertCssVariables({
    variables: { ...base.variables, ...custom.variables },
    light: { ...base.light, ...custom.light },
    dark: { ...base.dark, ...custom.dark },
  });
  mkdirSync(OUT_DIR, { recursive: true });
  writeFileSync(`${OUT_DIR}theme-vars.css`, css);
} finally {
  await server.close();
}
