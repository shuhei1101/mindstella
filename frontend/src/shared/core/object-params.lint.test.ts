// @vitest-environment node
import { describe, expect, test } from "vitest";

import { lintConfigOf, lintErrorsOf } from "@/testing/lint-rule";

/** 位置引数を検出する規則の名前 */
const RULE = "local/object-params";

/** コードの断片を位置引数の規則だけで検査し、誤りの数を返却する */
const errorsOf = async (code: string): Promise<number> => lintErrorsOf({ file: "frontend/src/shared/core/thread-ids.ts", rule: RULE, code });

describe("eslint.config.js の位置引数の検出", () => {
  // 位置引数を 2 つ以上受ける関数と関数型を、export の有無によらず誤りにする（正常系）
  test.each([
    "export const f = (a, b) => a;",
    "const f = (a, b) => a;",
    "const f = useCallback((a, b) => a, []);",
    "const f = React.useCallback((a, b) => a, []);",
    "class A { m(a, b) {} }",
    "class A { constructor(a, b) {} }",
    "class A { f = (a, b) => a; }",
    "const o = { f: (a, b) => a };",
    "const o = { f(a, b) {} };",
    "run([{ f: (a, b) => a }]);",
    "export type F = (a: string, b: string) => void;",
    "type P = { onOpen: (a: string, b: string) => void };",
    "type P = { onOpen: ((a: string, b: string) => void) | null };",
    "type P = { open(a: string, b: string): void };",
  ])("object_params_lint_error (%s)", async (source) => {
    // 実行・検証
    expect(await errorsOf(source)).toBe(1);
  });

  // オブジェクトを受ける関数・引数に直接記載するコールバック・as で型を断定した関数は合格にする（正常系）
  test.each([
    "export const f = ({ a, b }) => a;",
    "const f = ({ a, b }) => a;",
    "class A { m({ a, b }) {} }",
    "const o = { f: ({ a, b }) => a };",
    "list.sort((a, b) => a - b);",
    "new Promise((a, b) => a);",
    "useMutation({ onSuccess: (a, b) => a });",
    "new Proxy(t, { get: (a, b) => a });",
    "const f = ((a, b) => a) as F;",
    "export type F = (target: { a: string; b: string }) => void;",
  ])("object_params_lint_ok (%s)", async (source) => {
    // 実行・検証
    expect(await errorsOf(source)).toBe(0);
  });

  // ファイルの種類によらず誤りの指定にする（正常系）
  test.each([
    { name: "component", file: "frontend/src/shared/components/topbar.tsx" },
    { name: "record_text", file: "frontend/src/shared/components/record-text.tsx" },
    { name: "story", file: "frontend/src/shared/components/tooltip-layer.stories.tsx" },
    { name: "test", file: "frontend/src/shared/components/topbar.test.tsx" },
  ])("object_params_lint_files ($name)", async ({ file }) => {
    // 実行
    const { rules } = await lintConfigOf(file);
    // 検証（2 は error）
    expect(rules?.[RULE]).toEqual([2]);
  });
});
