// eslint.config.js の 1 つの規則だけでコードの断片を検査する、規則のテストの補助
import { fileURLToPath } from "node:url";

import { ESLint, Linter } from "eslint";
import tseslint from "typescript-eslint";

/** リポジトリの直下 */
const ROOT = fileURLToPath(new URL("../../../", import.meta.url));

/** ファイルに適用される ESLint の設定のうち、プラグインと規則と共有の設定 */
type FileLintConfig = Pick<Linter.Config, "plugins" | "rules" | "settings">;

/** ファイル（リポジトリの直下からのパス。無くてもよい）に適用される ESLint の設定を返却する */
export const lintConfigOf = async (file: string): Promise<FileLintConfig> => (await new ESLint({ cwd: ROOT }).calculateConfigForFile(file)) as FileLintConfig;

/** ファイルに適用される指定の規則だけでコードの断片を検査し、誤りの数を返却する。断片の構文の誤りは、規則の誤りと区別するため例外にする */
export const lintErrorsOf = async ({ file, rule, code }: { file: string; rule: string; code: string }): Promise<number> => {
  const { plugins = {}, rules = {}, settings = {} } = await lintConfigOf(file);
  const entry = rules[rule];
  if (entry === undefined) throw new Error(`${rule} の設定がありません`);
  const messages = new Linter({ configType: "flat", cwd: ROOT }).verify(
    code,
    [{ files: ["**/*.{ts,tsx}"], languageOptions: { parser: tseslint.parser }, plugins, settings, rules: { [rule]: entry } }],
    `${ROOT}${file}`,
  );
  const fatal = messages.find((message) => message.fatal);
  if (fatal !== undefined) throw new Error(fatal.message);
  return messages.filter((message) => message.ruleId === rule).length;
};
