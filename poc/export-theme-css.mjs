// PoC: theme.ts を Vite の ssrLoadModule で読み、Mantine の既定と追加の CSS 変数を 1 つの CSS に書き出す（Stylelint の referenceFiles）
import { writeFileSync } from "node:fs";

import { createServer } from "vite";

const server = await createServer({ configFile: "vite.poc.config.ts", server: { middlewareMode: true }, appType: "custom" });
try {
  const core = await server.ssrLoadModule("@mantine/core");
  const { theme, cssVariablesResolver } = await server.ssrLoadModule("/src/poc/theme.ts");
  const merged = core.mergeMantineTheme(core.DEFAULT_THEME, theme);
  const base = core.defaultCssVariablesResolver(merged);
  const extra = cssVariablesResolver(merged);
  const css = [core.convertCssVariables(base), core.convertCssVariables(extra)].join("\n");
  writeFileSync("/tmp/mindstella-poc/theme-vars.css", css);
  console.log(`theme-vars.css ${css.length}`);
} finally {
  await server.close();
}
