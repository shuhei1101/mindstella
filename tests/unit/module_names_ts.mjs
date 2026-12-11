// TS のファイルごとに、トップレベルで定義した名前と、そのうち export した名前を JSON で標準出力へ出す。
// 使い方: node module_names_ts.mjs {リポジトリの直下} < {リポジトリの直下からのパスの JSON の配列}
import { readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";

/** 宣言の文が export の修飾子を持ち、default でないか。 */
function isNamedExport(node) {
  const modifiers = ts.canHaveModifiers(node) ? (ts.getModifiers(node) ?? []) : [];
  const kinds = modifiers.map((m) => m.kind);
  return kinds.includes(ts.SyntaxKind.ExportKeyword) && !kinds.includes(ts.SyntaxKind.DefaultKeyword);
}

/** 分割代入を含む変数の束縛から識別子の名前を集める。 */
function bindingNames(name, out) {
  if (ts.isIdentifier(name)) {
    out.push(name.text);
    return;
  }
  for (const element of name.elements) {
    if (!ts.isOmittedExpression(element)) bindingNames(element.name, out);
  }
}

/** トップレベルの宣言の文が定義する名前を返却する。 */
function declaredNames(statement) {
  const out = [];
  if (ts.isVariableStatement(statement)) {
    for (const decl of statement.declarationList.declarations) bindingNames(decl.name, out);
  } else if (
    (ts.isFunctionDeclaration(statement) ||
      ts.isClassDeclaration(statement) ||
      ts.isInterfaceDeclaration(statement) ||
      ts.isTypeAliasDeclaration(statement) ||
      ts.isEnumDeclaration(statement)) &&
    statement.name
  ) {
    out.push(statement.name.text);
  }
  return out;
}

/** 1 つのファイルのトップレベルで定義した名前（defined）と、そのうち export した名前（exported）を返却する。 */
function fileNames(path) {
  const text = readFileSync(path, "utf8");
  const kind = path.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const source = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, false, kind);
  const exported = new Set();
  const local = new Set();
  const localExports = [];
  for (const statement of source.statements) {
    const names = declaredNames(statement);
    // 宣言に export が付くか
    if (isNamedExport(statement)) {
      // 付く: 定義して export した名前
      for (const n of names) exported.add(n);
    } else {
      // 付かない: export { x } で後から export されるかを確認するため記録する
      for (const n of names) local.add(n);
    }
    // from の無い export { x } だけを対象にする（from の付く再公開は定義に数えない）
    if (ts.isExportDeclaration(statement) && !statement.moduleSpecifier && statement.exportClause) {
      if (ts.isNamedExports(statement.exportClause)) {
        for (const spec of statement.exportClause.elements) {
          localExports.push({ local: (spec.propertyName ?? spec.name).text, name: spec.name.text });
        }
      }
    }
  }
  // export { x } のうち、このファイルで定義した名前だけを数える（import した名前の再公開を除く）
  for (const { local: localName, name } of localExports) {
    if (local.has(localName) && name !== "default") exported.add(name);
  }
  return { defined: [...new Set([...exported, ...local])].sort(), exported: [...exported].sort() };
}

const root = process.argv[2];
const files = JSON.parse(readFileSync(0, "utf8"));
const result = {};
for (const file of files) result[file] = fileNames(join(root, file));
process.stdout.write(JSON.stringify(result));
