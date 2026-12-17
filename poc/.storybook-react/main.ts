// PoC: Tailwind と index.css を読み込まない Storybook。ストーリーは frontend/src/poc/ だけ
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { StorybookConfig } from "@storybook/react-vite";

import { MDMARK_REF_META } from "../../.storybook-react/mdmark-ref.js";

const INDEX_HTML = fileURLToPath(new URL("../../frontend/index.html", import.meta.url));
const FONT_TAGS = /<link rel="(?:preconnect|stylesheet)" href="https:\/\/fonts\.[^>]*>/g;
const mdmarkRef = process.env["POC_MDMARK_REF"] ?? "develop";
const fontTags = (): string => (readFileSync(INDEX_HTML, "utf8").match(FONT_TAGS) ?? []).join("\n");

const config: StorybookConfig = {
  framework: { name: "@storybook/react-vite", options: { builder: { viteConfigPath: "vite.poc.config.ts" } } },
  stories: ["../../frontend/src/poc/**/*.stories.tsx"],
  core: { disableTelemetry: true },
  staticDirs: ["../../.storybook-react/public"],
  previewHead: (head) => `${head}\n${fontTags()}\n<meta name="${MDMARK_REF_META}" content="${mdmarkRef}">`,
  viteFinal: (viteConfig) => ({ ...viteConfig, root: undefined, build: { ...viteConfig.build, outDir: undefined, rollupOptions: {} } }),
};

export default config;
