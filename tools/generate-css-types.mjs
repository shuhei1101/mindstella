// CSS Modules のクラス名の型宣言（.d.ts）を、tsc と ESLint が参照するフォルダへ生成する
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { preprocessCSS, resolveConfig } from "vite";

/** CSS Modules を検索するフォルダ */
const SRC_DIR = fileURLToPath(new URL("../frontend/src/", import.meta.url));

/** 型宣言の出力先。frontend/tsconfig.json の rootDirs と paths が指す */
const OUT_DIR = fileURLToPath(new URL("../node_modules/.cache/mindstella/css-types/", import.meta.url));

/** フォルダの下の、名前が suffix で終わるファイルの相対パス（区切りは /） */
const listFiles = ({ dir, suffix }) =>
  readdirSync(dir, { recursive: true })
    .filter((path) => path.endsWith(suffix))
    .map((path) => path.split(sep).join("/"));

/** クラス名の並びを、CSS Modules 1 ファイル分の型宣言に変換する */
export const toDeclaration = (classNames) => {
  const properties = [...classNames].sort().map((name) => `  readonly ${JSON.stringify(name)}: string;\n`);
  return `declare const classes: {\n${properties.join("")}};\nexport default classes;\n`;
};

/** フォルダの下の全ての CSS Modules から、出力先からの相対パスごとの型宣言を作成する */
export const collectDeclarations = async ({ srcDir, config }) => {
  const declarations = new Map();
  for (const path of listFiles({ dir: srcDir, suffix: ".module.css" })) {
    const file = join(srcDir, path);
    try {
      const { modules } = await preprocessCSS(readFileSync(file, "utf8"), file, config);
      declarations.set(`${path}.d.ts`, toDeclaration(Object.keys(modules ?? {})));
    } catch (error) {
      // 変換の失敗に、対象ファイルのパスを付ける
      throw new Error(`${path}: ${error.message}`, { cause: error });
    }
  }
  return declarations;
};

/** 内容が変わった型宣言のみを書き込み、対象の無い型宣言のみを削除する */
export const syncDeclarations = ({ outDir, declarations }) => {
  mkdirSync(outDir, { recursive: true });
  // 同時に実行した検査が書き込み途中の内容を参照しないよう、プロセスごとの一時ファイルから改名で置き換える
  const temporary = `${resolve(outDir)}.${process.pid}.tmp`;
  for (const [path, content] of declarations) {
    const file = join(outDir, path);
    // 今の内容と同じ: 書き込まない
    if (existsSync(file) && readFileSync(file, "utf8") === content) continue;
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(temporary, content);
    renameSync(temporary, file);
  }
  for (const path of listFiles({ dir: outDir, suffix: ".d.ts" })) {
    if (!declarations.has(path)) rmSync(join(outDir, path), { force: true });
  }
};

/** Vite の設定を解決し、全ての型宣言を作成してから出力先に反映する */
export const main = async ({
  srcDir = SRC_DIR,
  outDir = OUT_DIR,
  inlineConfig = { configFile: fileURLToPath(new URL("../vite.config.ts", import.meta.url)), logLevel: "error" },
} = {}) => {
  const config = await resolveConfig(inlineConfig, "build");
  syncDeclarations({ outDir, declarations: await collectDeclarations({ srcDir, config }) });
};

// 直接実行した場合のみ生成する（単体テストは関数を import する）
if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await main();
