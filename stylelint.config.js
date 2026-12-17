// CSS（frontend/src の CSS Modules・画面全体のスタイル）の検査。色・px・フォントの直書きと、テーマに無い CSS 変数の参照を止める（knowledge の規約『Mantine のスタイル』）
// 無い CSS 変数の判定は、テーマを書き出した CSS（`npm run lint:css` が node_modules/.cache/mindstella/theme-vars.css へ書く）と Mantine の CSS を参照する
/** @type {import("stylelint").Config} */
export default {
  extends: ["stylelint-config-standard"],
  // referenceFiles は設定の最上位のキー（ルールの引数に記載すると参照されない）。設定ファイルからの相対の glob
  referenceFiles: ["node_modules/.cache/mindstella/theme-vars.css", "node_modules/@mantine/core/styles.css"],
  rules: {
    // postcss-preset-mantine の構文を許可する（Mantine の Stylelint の設定例）
    "at-rule-no-unknown": [true, { ignoreAtRules: ["mixin"] }],
    "at-rule-no-deprecated": [true, { ignoreAtRules: ["mixin"] }],
    "at-rule-prelude-no-invalid": [true, { ignoreAtRules: ["mixin"] }],
    // 画面幅の区切りは postcss-simple-vars の `$mantine-breakpoint-*` で書く
    "media-query-no-invalid": null,
    "function-no-unknown": [true, { ignoreFunctions: ["rem", "em", "light-dark", "alpha", "lighten", "darken"] }],
    "selector-pseudo-class-no-unknown": [true, { ignorePseudoClasses: ["global"] }],
    "selector-class-pattern": null,
    "custom-property-pattern": null,
    "keyframes-name-pattern": null,
    "no-descending-specificity": null,
    "declaration-block-no-redundant-longhand-properties": null,
    // 色・px・フォントの直書きを止める
    "color-no-hex": true,
    "color-named": "never",
    "function-disallowed-list": ["rgb", "rgba", "hsl", "hsla", "hwb", "lab", "lch", "oklab", "oklch"],
    "unit-disallowed-list": ["px", { ignoreFunctions: ["rem", "em"] }],
    "declaration-property-value-allowed-list": { "font-family": ["/^var\\(--mantine-/", "inherit"], font: ["inherit"] },
    // 参照する CSS に無い CSS 変数の参照を止める
    "no-unknown-custom-properties": true,
  },
};
