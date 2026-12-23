// CSS Modules の型宣言を生成するスクリプトの単体テスト
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

import ts from "typescript";
import { resolveConfig } from "vite";
import { afterEach, beforeEach, describe, expect, test } from "vitest";

import { collectDeclarations, main, syncDeclarations, toDeclaration } from "../../../tools/generate-css-types.mjs";

/** 更新日時の比較に使用する、過去の固定の日時 */
const PAST = new Date("2026-01-01T00:00:00Z");

/** テストごとの一時フォルダ */
let root;
/** CSS Modules を配置するフォルダ */
let srcDir;
/** 型宣言の出力先 */
let outDir;

beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "css-types-"));
  srcDir = join(root, "src");
  outDir = join(root, "out", "css-types");
  mkdirSync(srcDir);
});

afterEach(() => {
  rmSync(root, { recursive: true, force: true });
});

/** フォルダの下にファイルを作成する */
const write = ({ dir, path, content }) => {
  mkdirSync(dirname(join(dir, path)), { recursive: true });
  writeFileSync(join(dir, path), content);
};

/** リポジトリの設定ファイルを読み込まない Vite の設定 */
const inlineConfig = () => ({ configFile: false, root, logLevel: "silent" });

/** 型宣言の構文の誤りの数と、宣言したプロパティの名前 */
const parse = (declaration) => {
  const source = ts.createSourceFile("a.d.ts", declaration, ts.ScriptTarget.Latest, true);
  const names = [];
  const visit = (node) => {
    if (ts.isPropertySignature(node)) names.push(node.name.text);
    ts.forEachChild(node, visit);
  };
  visit(source);
  return { errors: source.parseDiagnostics.length, names };
};

describe("toDeclaration", () => {
  // クラス名のプロパティを名前の順に出力する（正常系）
  test("test_to_declaration", () => {
    // 実行
    const declaration = toDeclaration(["root", "label"]);
    // 検証
    expect(declaration).toMatch(/readonly "label": string;\s+readonly "root": string;/);
    expect(declaration.trimEnd().endsWith("export default classes;")).toBe(true);
  });

  // 識別子にできないクラス名も、正しい型宣言にする（正常系）
  test("test_to_declaration_when_not_identifier", () => {
    // 実行・検証
    expect(parse(toDeclaration(["foo-bar", "class", "a:b"]))).toEqual({ errors: 0, names: ["a:b", "class", "foo-bar"] });
  });

  // クラス名が無い CSS は、プロパティの無い型宣言にする（正常系）
  test("test_to_declaration_when_empty", () => {
    // 実行・検証
    expect(parse(toDeclaration([]))).toEqual({ errors: 0, names: [] });
  });
});

describe("collectDeclarations", () => {
  // *.module.css のみを、フォルダの並びを保って型宣言にする（正常系）
  test("test_collect_declarations", async () => {
    // 準備
    write({ dir: srcDir, path: "a.module.css", content: ".root { color: red; }" });
    write({ dir: srcDir, path: "sub/b.module.css", content: ".label { color: red; }" });
    write({ dir: srcDir, path: "c.css", content: ".other { color: red; }" });
    const config = await resolveConfig(inlineConfig(), "build");
    // 実行
    const declarations = await collectDeclarations({ srcDir, config });
    // 検証
    expect([...declarations.keys()].sort()).toEqual(["a.module.css.d.ts", "sub/b.module.css.d.ts"]);
    expect(parse(declarations.get("a.module.css.d.ts")).names).toEqual(["root"]);
    expect(parse(declarations.get("sub/b.module.css.d.ts")).names).toEqual(["label"]);
  });

  // 変換できない CSS は、対象ファイルを示して失敗する（異常系）
  test("test_collect_declarations_when_broken_css", async () => {
    // 準備
    write({ dir: srcDir, path: "sub/b.module.css", content: ".a {" });
    const config = await resolveConfig(inlineConfig(), "build");
    // 実行・検証
    await expect(collectDeclarations({ srcDir, config })).rejects.toThrow(/^sub\/b\.module\.css: /);
  });
});

describe("syncDeclarations", () => {
  /** 2 件の型宣言 */
  const both = () =>
    new Map([
      ["a.module.css.d.ts", "a"],
      ["sub/b.module.css.d.ts", "b"],
    ]);

  // 出力先が無い場合に、フォルダごと作成する（正常系）
  test("test_sync_declarations", () => {
    // 実行
    syncDeclarations({ outDir, declarations: both() });
    // 検証
    expect(readFileSync(join(outDir, "a.module.css.d.ts"), "utf8")).toBe("a");
    expect(readFileSync(join(outDir, "sub/b.module.css.d.ts"), "utf8")).toBe("b");
    expect(readdirSync(dirname(outDir))).toEqual(["css-types"]);
  });

  // 内容が同じファイルは書き込まない（正常系）
  test("test_sync_declarations_when_unchanged", () => {
    // 準備
    syncDeclarations({ outDir, declarations: both() });
    for (const path of both().keys()) utimesSync(join(outDir, path), PAST, PAST);
    // 実行
    syncDeclarations({ outDir, declarations: both().set("a.module.css.d.ts", "changed") });
    // 検証
    expect(readFileSync(join(outDir, "a.module.css.d.ts"), "utf8")).toBe("changed");
    expect(statSync(join(outDir, "a.module.css.d.ts")).mtimeMs).not.toBe(PAST.getTime());
    expect(readFileSync(join(outDir, "sub/b.module.css.d.ts"), "utf8")).toBe("b");
    expect(statSync(join(outDir, "sub/b.module.css.d.ts")).mtimeMs).toBe(PAST.getTime());
  });

  // 削除した CSS の型宣言を残さない（正常系）
  test("test_sync_declarations_when_css_removed", () => {
    // 準備
    syncDeclarations({ outDir, declarations: both() });
    // 実行
    syncDeclarations({ outDir, declarations: new Map([["a.module.css.d.ts", "a"]]) });
    // 検証
    expect(existsSync(join(outDir, "a.module.css.d.ts"))).toBe(true);
    expect(existsSync(join(outDir, "sub/b.module.css.d.ts"))).toBe(false);
  });
});

describe("main", () => {
  // CSS Modules の型宣言を出力先に生成する（正常系）
  test("test_main", async () => {
    // 準備
    write({ dir: srcDir, path: "a.module.css", content: ".root { color: red; }" });
    // 実行
    await main({ srcDir, outDir, inlineConfig: inlineConfig() });
    // 検証
    expect(parse(readFileSync(join(outDir, "a.module.css.d.ts"), "utf8")).names).toEqual(["root"]);
  });

  // 失敗した場合に、前回の型宣言を変更しない（異常系）
  test("test_main_when_broken_css", async () => {
    // 準備
    write({ dir: srcDir, path: "a.module.css", content: ".root { color: red; }" });
    await main({ srcDir, outDir, inlineConfig: inlineConfig() });
    const before = readFileSync(join(outDir, "a.module.css.d.ts"), "utf8");
    write({ dir: srcDir, path: "a.module.css", content: ".renamed { color: red; }" });
    write({ dir: srcDir, path: "b.module.css", content: ".a {" });
    // 実行・検証
    await expect(main({ srcDir, outDir, inlineConfig: inlineConfig() })).rejects.toThrow(/^b\.module\.css: /);
    expect(readFileSync(join(outDir, "a.module.css.d.ts"), "utf8")).toBe(before);
  });
});
