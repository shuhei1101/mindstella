// PoC: CSS Modules の値の直書きと無い CSS 変数の参照を検査する（規約『Mantine のスタイル』の lint）
export default {
  referenceFiles: ["/tmp/mindstella-poc/theme-vars.css", "../../node_modules/@mantine/core/styles.css"],
  extends: ["stylelint-config-standard"],
  rules: {
    "color-no-hex": true,
    "color-named": "never",
    "function-disallowed-list": ["rgb", "rgba", "hsl", "hsla", "hwb", "lab", "lch", "oklab", "oklch"],
    "unit-disallowed-list": [["px"], { ignoreFunctions: ["rem", "em"] }],
    "declaration-property-value-allowed-list": { "font-family": ["/^var\\(--mantine-font-family(-monospace|-headings)?\\)$/", "inherit"] },
    "no-unknown-custom-properties": true,
    "at-rule-no-unknown": [true, { ignoreAtRules: ["mixin"] }],
    "at-rule-prelude-no-invalid": [true, { ignoreAtRules: ["mixin"] }],
    "function-no-unknown": [true, { ignoreFunctions: ["rem", "em", "light-dark", "alpha", "lighten", "darken"] }],
    "selector-class-pattern": null,
    "custom-property-pattern": null,
  },
};
