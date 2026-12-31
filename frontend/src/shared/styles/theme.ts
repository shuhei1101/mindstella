// デザイン方針の値を Mantine のテーマ 1 つに集約し、テーマに無い値を --mantine- で始まる CSS 変数として追加する
import { ActionIcon, Button, Checkbox, createTheme, Input, InputWrapper, Menu, Modal, ModalHeader, ModalRoot, Popover, rem, Textarea, type CSSVariablesResolver, type VariantColorsResolver } from "@mantine/core";

import breakpoints from "./breakpoints.json";
import classes from "./theme.module.css";

/** プリミティブ（明暗で同じ生の値。デザイン方針の見本の値） */
const P = {
  zinc0: "#ffffff",
  zinc50: "#fafafa",
  zinc75: "#f5f5f7",
  zinc100: "#f4f4f5",
  zinc300: "#d4d4d8",
  zinc400: "#a1a1aa",
  zinc450: "#71717a",
  zinc500: "#6b6b74",
  zinc600: "#52525b",
  zinc700: "#3f3f46",
  zinc800: "#27272a",
  zinc900: "#18181b",
  ink0: "#000000",
  ink50: "#0b0b0c",
  ink100: "#131316",
  ink150: "#16161a",
  ink200: "#1b1b1f",
  ink250: "#1d1d22",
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
  kindDecLight: "#3f8f7c",
  kindDecDark: "#7ee0c3",
  kindTaskLight: "#5b7fc9",
  kindTaskDark: "#8fb4ff",
  kindResLight: "#c08a3e",
  kindResDark: "#f5c37a",
  kindDocLight: "#8a6fc4",
  kindDocDark: "#c9b2ff",
  kindTermLight: "#5f6873",
  kindTermDark: "#b6bfcc",
  kindNoteLight: "#a48466",
  kindNoteDark: "#c7a98d",
  kindLogLight: "#b9bec5",
  kindLogDark: "#6f7782",
} as const;

/** 見た目の種類ごとの色: filled は主な操作（color="red" は取り消せない操作）、subtle は背景の無いボタン、default は枠線のボタン、light は補助の操作 */
const variantColorResolver: VariantColorsResolver = ({ variant, color }) => {
  const none = `${rem(1)} solid transparent`;
  if (variant === "filled" && color === "red") return { background: "var(--mantine-color-error)", hover: "color-mix(in oklab, var(--mantine-color-error) 90%, transparent)", color: "var(--mantine-color-error-contrast)", border: none };
  if (variant === "subtle") return { background: "transparent", hover: "var(--mantine-color-default-hover)", color: "currentcolor", hoverColor: "var(--mantine-color-text)", border: none };
  if (variant === "default") return { background: "transparent", hover: "var(--mantine-color-default-hover)", color: "currentcolor", border: `${rem(1)} solid var(--mantine-color-default-border)` };
  if (variant === "light") return { background: "var(--mantine-color-muted)", hover: "var(--mantine-color-default-hover)", color: "var(--mantine-color-text)", border: none };
  return { background: "var(--mantine-primary-color-filled)", hover: "var(--mantine-primary-color-filled-hover)", color: "var(--mantine-primary-color-contrast)", border: none };
};

/** モーダルの既定: 中央に開き、窓いっぱいまで広げられ、開閉の動きを持たない */
const MODAL_DEFAULTS = { centered: true, size: "32rem", xOffset: 0, yOffset: 0, padding: 0, radius: "sm", shadow: "lg", transitionProps: { duration: 0 } } as const;

export const theme = createTheme({
  fontFamily: '"IBM Plex Sans JP", system-ui, sans-serif',
  fontFamilyMonospace: '"JetBrains Mono", ui-monospace, Consolas, monospace',
  fontSizes: { xs: "0.75rem", sm: "0.8125rem", md: "0.875rem", lg: "0.9375rem", xl: "2.75rem" },
  lineHeights: { md: "1.6" },
  radius: { xs: "4px", sm: "4px", md: "4px", lg: "4px", xl: "4px" },
  defaultRadius: "sm",
  shadows: {
    md: "0 4px 6px -1px rgb(0 0 0 / 0.1), 0 2px 4px -2px rgb(0 0 0 / 0.1)",
    lg: "0 10px 15px -3px rgb(0 0 0 / 0.1), 0 4px 6px -4px rgb(0 0 0 / 0.1)",
  },
  breakpoints,
  variantColorResolver,
  cursorType: "pointer",
  // 押したときにボタンを沈ませない（今のボタンの見た目を保つ）
  activeClassName: "",
  components: {
    // ボタンは高さ 32px・左右の余白 10px・文字 13px
    Button: Button.extend({
      classNames: { root: classes.button, label: classes.buttonLabel },
      vars: () => ({ root: { "--button-height": "var(--mantine-size-control)", "--button-padding-x": rem(10), "--button-fz": "var(--mantine-font-size-sm)", "--button-radius": "var(--mantine-radius-sm)" } }),
    }),
    // 印だけのボタンは 32px の正方形
    ActionIcon: ActionIcon.extend({
      classNames: { root: classes.actionIcon },
      vars: () => ({ root: { "--ai-size": "var(--mantine-size-control)", "--ai-radius": "var(--mantine-radius-sm)" } }),
    }),
    // 入力欄・テキストエリア・セレクトは高さ 32px・文字 13px・左右の余白 8px
    Input: Input.extend({
      classNames: { wrapper: classes.inputWrapper, input: classes.input },
      vars: () => ({ wrapper: { "--input-height": "var(--mantine-size-control)", "--input-fz": "var(--mantine-font-size-sm)", "--input-radius": "var(--mantine-radius-sm)" } }),
    }),
    // 入力欄のラベル（Input.Label）は中太（Mantine は InputWrapper の指定を参照する）
    InputWrapper: InputWrapper.extend({ classNames: { label: classes.inputLabel } }),
    // テキストエリアは上下の余白も 8px
    Textarea: Textarea.extend({ vars: () => ({ wrapper: { "--input-padding-y": rem(8) } }) }),
    // チェックボックスは 16px の正方形を主な色で塗る
    Checkbox: Checkbox.extend({
      vars: () => ({ root: { "--checkbox-size": rem(16), "--checkbox-radius": "var(--mantine-radius-sm)", "--checkbox-color": "var(--mantine-primary-color-filled)" } }),
      classNames: { input: classes.checkbox },
    }),
    // モーダルの面・枠線・余白は classNames で指定する
    Modal: Modal.extend({
      defaultProps: MODAL_DEFAULTS,
      classNames: { overlay: classes.modalOverlay, inner: classes.modalInner, content: classes.modalContent, header: classes.modalHeader, title: classes.modalTitle },
    }),
    // モーダルの見出しの header を banner のランドマークにしない（トップバーの header と重ならない）
    ModalHeader: ModalHeader.extend({ defaultProps: { role: "none" } }),
    // 複合の API（Modal.Root）にも同じ既定を指定する
    ModalRoot: ModalRoot.extend({ defaultProps: MODAL_DEFAULTS, classNames: { inner: classes.modalInner } }),
    // ポップオーバーは基準の要素から 6px 離し、開閉の動きを持たず、閉じたら基準の要素へフォーカスを戻す
    Popover: Popover.extend({ defaultProps: { offset: 6, shadow: "lg", radius: "sm", returnFocus: true, transitionProps: { duration: 0 } }, classNames: { dropdown: classes.dropdown } }),
    Menu: Menu.extend({ classNames: { dropdown: classes.dropdown } }),
  },
});

/** 明暗で値の違うトークン（キーは --mantine- の後ろ） */
const LIGHT = {
  "color-body": P.zinc75,
  "color-text": P.zinc900,
  "color-default": P.zinc0,
  "color-default-hover": P.zinc100,
  "color-default-color": P.zinc900,
  "color-default-border": P.zinc300,
  "color-dimmed": P.zinc600,
  "color-placeholder": P.zinc500,
  "color-anchor": P.teal700,
  "color-error": P.red700,
  "color-error-contrast": P.zinc0,
  "primary-color-filled": P.zinc900,
  "primary-color-contrast": P.zinc50,
  "color-muted": P.zinc100,
  "color-subtle": P.zinc500,
  "color-popover": P.zinc0,
  "color-thead": P.zinc50,
  "color-mark": P.teal700,
  "color-on-mark": P.zinc0,
  "color-st-done": P.green700,
  "color-st-open": P.blue700,
  "color-st-review": P.red700,
  "color-st-hold": P.amber700,
  "color-st-loose": P.violet700,
  "color-st-off": P.zinc450,
  "color-hit": P.yellow200,
  "color-topbar-bg": P.zinc900,
  "color-topbar-fg": P.zinc50,
  "color-topbar-fg-2": P.zinc400,
  "color-topbar-line": P.zinc700,
  "color-topbar-hover": P.zinc800,
  "color-topbar-danger": P.red300,
  "color-topbar-unread": P.teal400,
  "color-topbar-working": P.teal400,
  "color-kind-dec": P.kindDecLight,
  "color-kind-task": P.kindTaskLight,
  "color-kind-res": P.kindResLight,
  "color-kind-doc": P.kindDocLight,
  "color-kind-term": P.kindTermLight,
  "color-kind-note": P.kindNoteLight,
  "color-kind-log": P.kindLogLight,
} as const;

const DARK = {
  "color-body": P.ink50,
  "color-text": P.ink900,
  "color-default": P.ink100,
  "color-default-hover": P.ink250,
  "color-default-color": P.ink900,
  "color-default-border": P.ink400,
  "color-dimmed": P.ink700,
  "color-placeholder": P.ink600,
  "color-anchor": P.teal400,
  "color-error": P.red300,
  "color-error-contrast": P.ink50,
  "primary-color-filled": P.ink900,
  "primary-color-contrast": P.ink50,
  "color-muted": P.ink200,
  "color-subtle": P.ink600,
  "color-popover": P.ink200,
  "color-thead": P.ink150,
  "color-mark": P.teal400,
  "color-on-mark": P.ink50,
  "color-st-done": P.green300,
  "color-st-open": P.blue300,
  "color-st-review": P.red300,
  "color-st-hold": P.amber300,
  "color-st-loose": P.violet300,
  "color-st-off": P.ink600,
  "color-hit": P.yellow900,
  "color-topbar-bg": P.ink0,
  "color-topbar-fg": P.ink900,
  "color-topbar-fg-2": P.zinc400,
  "color-topbar-line": P.ink400,
  "color-topbar-hover": P.ink250,
  "color-topbar-danger": P.red300,
  "color-topbar-unread": P.teal400,
  "color-topbar-working": P.teal400,
  "color-kind-dec": P.kindDecDark,
  "color-kind-task": P.kindTaskDark,
  "color-kind-res": P.kindResDark,
  "color-kind-doc": P.kindDocDark,
  "color-kind-term": P.kindTermDark,
  "color-kind-note": P.kindNoteDark,
  "color-kind-log": P.kindLogDark,
} as const satisfies Record<keyof typeof LIGHT, string>;

const prefixed = (values: Record<string, string>): Record<string, string> =>
  Object.fromEntries(Object.entries(values).map(([key, value]) => [`--mantine-${key}`, value]));

export const cssVariablesResolver: CSSVariablesResolver = () => ({
  variables: {
    "--mantine-size-control": "32px",
    // コメントの入力欄の 1 行の高さ（文字の行の高さ + 上下の余白と枠線）。入力欄・波形・並ぶボタンで共有する
    "--mantine-size-comment-line": `calc(var(--mantine-font-size-sm) * var(--mantine-line-height-md) + ${rem(18)})`,
    "--mantine-size-target-min": "24px",
    "--mantine-color-border-soft": "color-mix(in oklab, var(--mantine-color-default-border) 55%, var(--mantine-color-default))",
    "--mantine-color-mark-weak": "color-mix(in oklab, var(--mantine-color-mark) 8%, var(--mantine-color-default))",
    "--mantine-color-mark-line": "color-mix(in oklab, var(--mantine-color-mark) 45%, var(--mantine-color-default))",
    "--mantine-color-row-hover": "color-mix(in oklab, var(--mantine-color-text) 4%, var(--mantine-color-default))",
    "--mantine-color-row-selected": "color-mix(in oklab, var(--mantine-color-mark) 14%, var(--mantine-color-default))",
    "--mantine-color-tab-selected": "color-mix(in oklab, var(--mantine-color-mark) 22%, var(--mantine-color-default))",
    "--mantine-color-diff-changed": "var(--mantine-color-st-hold)",
    "--mantine-primary-color-filled-hover": "color-mix(in oklab, var(--mantine-primary-color-filled) 90%, transparent)",
    "--mantine-color-scrim": "color-mix(in oklab, var(--mantine-color-text) 40%, transparent)",
    "--mantine-color-df-add": "var(--mantine-color-st-done)",
    "--mantine-color-df-del": "var(--mantine-color-st-review)",
    "--mantine-color-df-chg": "var(--mantine-color-st-hold)",
    "--mantine-color-df-add-bg": "color-mix(in oklab, var(--mantine-color-st-done) 14%, var(--mantine-color-default))",
    "--mantine-color-df-del-bg": "color-mix(in oklab, var(--mantine-color-st-review) 12%, var(--mantine-color-default))",
    "--mantine-color-df-chg-bg": "color-mix(in oklab, var(--mantine-color-st-hold) 16%, var(--mantine-color-default))",
    "--mantine-color-df-add-word-bg": "color-mix(in oklab, var(--mantine-color-st-done) 40%, var(--mantine-color-default))",
    "--mantine-color-df-del-word-bg": "color-mix(in oklab, var(--mantine-color-st-review) 36%, var(--mantine-color-default))",
    "--mantine-shadow-pin-edge": "6px 0 8px -6px color-mix(in oklab, var(--mantine-color-text) 22%, transparent)",
  },
  light: prefixed(LIGHT),
  dark: prefixed(DARK),
});
