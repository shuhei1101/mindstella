// PoC: デザイン方針のトークンを Mantine のテーマ 1 つへ移す（値は tokens.css のまま）
import { createTheme, type CSSVariablesResolver } from "@mantine/core";

import breakpoints from "./breakpoints.json";

/** tokens.css のプリミティブ（明暗で同じ生の値） */
const P = {
  zinc0: "#ffffff",
  zinc50: "#fafafa",
  zinc75: "#f5f5f7",
  zinc100: "#f4f4f5",
  zinc300: "#d4d4d8",
  zinc450: "#71717a",
  zinc500: "#6b6b74",
  zinc600: "#52525b",
  zinc900: "#18181b",
  ink0: "#000000",
  ink50: "#0b0b0c",
  ink100: "#131316",
  ink150: "#16161a",
  ink200: "#1b1b1f",
  ink400: "#33333a",
  ink600: "#8f8f99",
  ink700: "#b4b4bc",
  ink900: "#ededef",
  teal400: "#2dd4bf",
  teal700: "#0f766e",
  green700: "#15803d",
  green300: "#4ade80",
  blue700: "#1d4ed8",
  blue300: "#7aa2ff",
  red700: "#b91c1c",
  red300: "#f87171",
  amber700: "#b45309",
  amber300: "#fbbf24",
  violet700: "#6d28d9",
  violet300: "#c4a7ff",
  yellow200: "#fde68a",
  yellow900: "#5c4a12",
} as const;

export const theme = createTheme({
  fontFamily: '"IBM Plex Sans JP", system-ui, sans-serif',
  fontFamilyMonospace: '"JetBrains Mono", ui-monospace, Consolas, monospace',
  fontSizes: { xs: "0.75rem", sm: "0.8125rem", md: "0.875rem", lg: "0.9375rem", xl: "2.75rem" },
  radius: { xs: "3px", sm: "4px", md: "4px", lg: "4px", xl: "4px" },
  defaultRadius: "sm",
  breakpoints,
});

/** 明暗で値の違うセマンティックのトークン（キーは --mantine-color- の後ろ） */
const LIGHT = {
  body: P.zinc75,
  text: P.zinc900,
  default: P.zinc0,
  "default-border": P.zinc300,
  dimmed: P.zinc600,
  muted: P.zinc100,
  subtle: P.zinc500,
  thead: P.zinc50,
  mark: P.teal700,
  "st-done": P.green700,
  "st-open": P.blue700,
  "st-review": P.red700,
  "st-hold": P.amber700,
  "st-loose": P.violet700,
  "st-off": P.zinc450,
  hit: P.yellow200,
  "topbar-bg": P.zinc900,
  "topbar-fg": P.zinc50,
} as const;

const DARK = {
  body: P.ink50,
  text: P.ink900,
  default: P.ink100,
  "default-border": P.ink400,
  dimmed: P.ink700,
  muted: P.ink200,
  subtle: P.ink600,
  thead: P.ink150,
  mark: P.teal400,
  "st-done": P.green300,
  "st-open": P.blue300,
  "st-review": P.red300,
  "st-hold": P.amber300,
  "st-loose": P.violet300,
  "st-off": P.ink600,
  hit: P.yellow900,
  "topbar-bg": P.ink0,
  "topbar-fg": P.ink900,
} as const satisfies Record<keyof typeof LIGHT, string>;

const prefixed = (values: Record<string, string>): Record<string, string> =>
  Object.fromEntries(Object.entries(values).map(([key, value]) => [`--mantine-color-${key}`, value]));

export const cssVariablesResolver: CSSVariablesResolver = () => ({
  variables: {
    "--mantine-size-target-min": "24px",
    "--mantine-color-border-soft": "color-mix(in oklab, var(--mantine-color-default-border) 55%, var(--mantine-color-default))",
    "--mantine-color-mark-weak": "color-mix(in oklab, var(--mantine-color-mark) 8%, var(--mantine-color-default))",
    "--mantine-color-mark-line": "color-mix(in oklab, var(--mantine-color-mark) 45%, var(--mantine-color-default))",
    "--mantine-color-row-hover": "color-mix(in oklab, var(--mantine-color-text) 4%, var(--mantine-color-default))",
  },
  light: prefixed(LIGHT),
  dark: prefixed(DARK),
});
