// React の側（frontend/src）だけに当てる ESLint の設定
import js from "@eslint/js";
import eslintConfigPrettier from "eslint-config-prettier";
import boundaries from "eslint-plugin-boundaries";
import importPlugin from "eslint-plugin-import";
import jsxA11y from "eslint-plugin-jsx-a11y";
import reactHooks from "eslint-plugin-react-hooks";
import sonarjs from "eslint-plugin-sonarjs";
import tseslint from "typescript-eslint";

/** enum を禁じる指定 */
const NO_ENUM = { selector: "TSEnumDeclaration", message: "enum は使わず、as const のオブジェクトか文字列のユニオンにする" };

/** アイコンのみのボタンの title。キーボードのフォーカスでも出すため、共通のツールチップ（data-tooltip）で指定する */
const NO_ICON_BUTTON_TITLE = { selector: "JSXOpeningElement[name.name='ActionIcon'] > JSXAttribute[name.name='title']", message: "ActionIcon の名前は title でなく data-tooltip で出す" };

/** スタイルの値の直書き（`style` の 16 進・rgb()・px・数値と、余白を除く Mantine の style props）。色・大きさは部品の props か CSS Modules（`var(--mantine-*)`）で指定する（knowledge の規約『Mantine のスタイル』） */
const STYLE_MESSAGE = "style に色・px・数値を直書きせず、style props は余白だけにする。色・大きさは部品の props か CSS Modules で指定する";
const NO_HARDCODED_STYLE = [
  "JSXAttribute[name.name='style'] Literal[value=/#[0-9a-fA-F]{3,8}\\b|rgba?\\(|hsla?\\(|\\dpx\\b/]",
  "JSXAttribute[name.name='style'] TemplateElement[value.raw=/#[0-9a-fA-F]{3,8}\\b|rgba?\\(|\\dpx\\b/]",
  "JSXAttribute[name.name='style'] Property > Literal[raw=/^-?[0-9]/]",
  "JSXOpeningElement[name.name=/^[A-Z]/] > JSXAttribute[name.name=/^(c|bg|bd|bdrs|fz|fw|ff|lh|lts|ta|tt|td|w|h|miw|maw|mih|mah)$/]",
].map((selector) => ({ selector, message: STYLE_MESSAGE }));

/** 記録の文字（項目・スレッドの title・summary と titleOf の結果）を JSX の子に直接描く記載。部品『記録の文字』（RecordText）で描く */
const RECORD_TEXT_CHILD = ":matches(JSXElement, JSXFragment) > JSXExpressionContainer > ";
const RECORD_TEXT_SELECTORS = [
  "MemberExpression[property.name=/^(title|summary)$/]",
  "ChainExpression > MemberExpression[property.name=/^(title|summary)$/]",
  "Identifier[name=/^(title|summary)$/]",
  'CallExpression[callee.name="titleOf"]',
].map((selector) => ({
  selector: `${RECORD_TEXT_CHILD}${selector}`,
  message: "記録の文字は RecordText で描く。記録の文字でない title は理由を記載した eslint-disable-next-line で除外する",
}));

/** 待ちの上限を省いた `vi.waitFor`・`vi.waitUntil`。既定の上限（1 秒）は設定で変更できず、負荷が高い間に時間切れになる */
const WAIT_WITHOUT_TIMEOUT = {
  selector: 'CallExpression[callee.object.name="vi"][callee.property.name=/^(waitFor|waitUntil)$/][arguments.length=1]',
  message: "vi.waitFor・vi.waitUntil の第 2 引数に WAIT_TIMEOUT_MS（@/testing/wait-timeout）を指定する",
};

/** 押せる要素のカーソルを pointer に統一する指定が無いテーマ。Mantine の既定は default（knowledge の規約『Mantine のスタイル』） */
const THEME_WITHOUT_CURSOR_TYPE = {
  selector: "CallExpression[callee.name='createTheme'] > ObjectExpression:not(:has(> Property[key.name='cursorType'][value.value='pointer']))",
  message: 'createTheme に cursorType: "pointer" を指定する',
};

/** 位置引数を 2 つ以上受ける関数 */
const POSITIONAL_PARAMS_FUNCTION = ":matches(ArrowFunctionExpression, FunctionExpression)[params.length>1]";

/** 位置引数の検査の対象。呼び出し・new の引数に直接記載する関数とオブジェクトは、呼び出す側が引数を決めるため、useCallback を除いて含めない */
const POSITIONAL_PARAMS_SELECTORS = [
  `VariableDeclarator > ${POSITIONAL_PARAMS_FUNCTION}`,
  `CallExpression:matches([callee.name='useCallback'], [callee.property.name='useCallback']) > ${POSITIONAL_PARAMS_FUNCTION}`,
  `:matches(MethodDefinition, PropertyDefinition) > ${POSITIONAL_PARAMS_FUNCTION}`,
  `:not(CallExpression, NewExpression) > ObjectExpression > Property > ${POSITIONAL_PARAMS_FUNCTION}`,
  ":matches(TSFunctionType, TSMethodSignature)[params.length>1]",
];

/** 位置引数の検査。eslint-disable-next-line で除外した行でほかの検査を無効にしないため、no-restricted-syntax に加えずに規則にする */
const OBJECT_PARAMS_RULE = {
  meta: { type: "suggestion", schema: [], messages: { objectParams: "引数が 2 つ以上のときは、1 つのオブジェクトで受ける" } },
  create: (context) => Object.fromEntries(POSITIONAL_PARAMS_SELECTORS.map((selector) => [selector, (node) => { context.report({ node, messageId: "objectParams" }); }])),
};

export default tseslint.config(
  { ignores: ["frontend/src/shared/api/generated/**", "frontend/src/route-tree.gen.ts", "plugins/**", "tests/**", "docs/mock/**", "node_modules/**", "storybook-react-static/**", ".storybook-react/public/**"] },
  {
    files: ["frontend/src/**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.strictTypeChecked],
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    plugins: {
      boundaries,
      import: importPlugin,
      "jsx-a11y": jsxA11y,
      "react-hooks": reactHooks,
      sonarjs,
      local: { rules: { "object-params": OBJECT_PARAMS_RULE } },
    },
    settings: {
      "import/resolver": { typescript: { project: "frontend/tsconfig.json" } },
      "boundaries/elements": [
        { type: "app", pattern: "frontend/src/app/**" },
        { type: "routes", pattern: "frontend/src/routes/**" },
        { type: "features", pattern: "frontend/src/features/*/**", capture: ["feature"] },
        { type: "shared", pattern: "frontend/src/shared/**" },
      ],
    },
    rules: {
      ...reactHooks.configs["recommended-latest"].rules,
      ...jsxA11y.flatConfigs.recommended.rules,
      "@typescript-eslint/no-deprecated": "error",
      "@typescript-eslint/switch-exhaustiveness-check": "error",
      "@typescript-eslint/consistent-type-assertions": ["error", { assertionStyle: "as", objectLiteralTypeAssertions: "never" }],
      "sonarjs/cognitive-complexity": ["error", 15],
      "func-style": ["error", "expression"],
      "@typescript-eslint/consistent-type-definitions": ["error", "type"],
      "no-restricted-syntax": ["error", NO_ENUM, NO_ICON_BUTTON_TITLE, ...NO_HARDCODED_STYLE],
      "local/object-params": "error",
      "import/no-default-export": "error",
      "@typescript-eslint/no-non-null-assertion": "error",
      "boundaries/dependencies": [
        "error",
        {
          default: "disallow",
          policies: [
            { from: { element: { type: "app" } }, allow: { to: { element: { types: ["app", "routes", "features", "shared"] } } } },
            { from: { element: { type: "routes" } }, allow: { to: { element: { types: ["app", "routes", "features", "shared"] } } } },
            { from: { element: { type: "features" } }, allow: { to: { element: { types: ["shared"] } } } },
            // 機能のフォルダは、同じ機能の中だけを import できる
            { from: { element: { type: "features" } }, allow: { to: { element: { type: "features", captured: { feature: "{{ from.element.captured.feature }}" } } } } },
            { from: { element: { type: "shared" } }, allow: { to: { element: { types: ["shared"] } } } },
          ],
        },
      ],
    },
  },
  {
    // テストで、待ちの上限の指定漏れを誤りにする
    files: ["frontend/src/**/*.test.{ts,tsx}"],
    rules: { "no-restricted-syntax": ["error", NO_ENUM, NO_ICON_BUTTON_TITLE, ...NO_HARDCODED_STYLE, WAIT_WITHOUT_TIMEOUT] },
  },
  {
    // テーマのファイルで、cursorType の指定漏れを誤りにする
    files: ["frontend/src/shared/styles/theme.ts"],
    rules: { "no-restricted-syntax": ["error", NO_ENUM, NO_ICON_BUTTON_TITLE, ...NO_HARDCODED_STYLE, THEME_WITHOUT_CURSOR_TYPE] },
  },
  {
    // 記録の文字を描く部品そのもの・ストーリー・テストを除き、記録の文字を JSX の子に直接描く記載を誤りにする
    files: ["frontend/src/**/*.tsx"],
    ignores: ["frontend/src/shared/components/record-text.tsx", "frontend/src/**/*.stories.tsx", "frontend/src/**/*.test.tsx"],
    rules: { "no-restricted-syntax": ["error", NO_ENUM, NO_ICON_BUTTON_TITLE, ...NO_HARDCODED_STYLE, ...RECORD_TEXT_SELECTORS] },
  },
  {
    // Storybook のストーリーは default export を求める
    files: ["frontend/src/**/*.stories.tsx"],
    rules: { "import/no-default-export": "off" },
  },
  eslintConfigPrettier,
);
