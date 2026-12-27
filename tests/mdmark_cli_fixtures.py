"""`commit` の本文の点検が使用する mdmark の CLI と npm の代わり（結合テストの共通の関数）。

偽の CLI は、決めた行を出力する Node.js のスクリプトで、常駐サーバーの状態のフォルダへ取得済みとして配置する。
偽の npm は、呼ばれた引数を記録し、一時のフォルダへ偽の CLI を配置する。常駐サーバーの `PATH` の先頭に入れ、実際の npm へ通信させない。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import cast

from json_values import as_strs

# 取得したフォルダの中の、CLI の本体のパス
CLI_SCRIPT = Path("node_modules/@shuhei_nishikawa/mdmark/dist/cli.js")

# 取得したフォルダの中の、mdmark の package.json のパスと、CLI を宣言する中身・宣言しない中身
PACKAGE_JSON = Path("node_modules/@shuhei_nishikawa/mdmark/package.json")
DECLARED_PACKAGE = json.dumps({"name": "@shuhei_nishikawa/mdmark", "bin": {"mdmark": "dist/cli.js"}})
UNDECLARED_PACKAGE = json.dumps({"name": "@shuhei_nishikawa/mdmark"})

# 状態のフォルダの環境変数が指すフォルダからの、CLI をバージョンごとに配置するフォルダ
CLI_DIR = Path("mindstella/mdmark-cli")

# 偽の npm が、呼ばれた引数を 1 行に 1 回ずつ書き込むファイルの名前
NPM_RECORD = "npm-calls.jsonl"

# text は `check --text`、config は `check --config` で、lines に出力する行を加える処理
CLI_TEMPLATE = """const fs = require("node:fs");
const isText = process.argv.includes("--text");
const source = isText ? fs.readFileSync(0, "utf-8").split("\\n") : [];
const lines = [];
if (isText) {{ {text} }} else {{ {config} }}
for (const line of lines) console.log(line);
console.log(`ずれ ${{lines.length}} 件`);
process.exitCode = lines.length > 0 ? 1 : 0;
"""

# 本文の `WARN` を含む行ごとに、その行の記載の警告を出力する処理
WARN_LINES = (
    'source.forEach((line, index) => { if (line.includes("WARN")) '
    "lines.push(`-:${index + 1}: syntax_warning: 記法の誤りです。修正してください。`); });"
)

NPM_TEMPLATE = """#!{python}
import json
import sys
from pathlib import Path

args = sys.argv[1:]
with Path({record!r}).open("a", encoding="utf-8") as file:
    file.write(json.dumps(args) + "\\n")
if {exit_code}:
    sys.stderr.write("npm error 取得できません\\n")
    sys.exit({exit_code})
for folder in [args[args.index("--prefix") + 1], *{also!r}]:
    script = Path(folder) / {script!r}
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text({source!r}, encoding="utf-8")
    (Path(folder) / {package_json!r}).write_text({package!r}, encoding="utf-8")
"""


def cli_source(*, text: str = "", config: str = "") -> str:
    """`check --text` と `check --config` の処理から、偽の CLI の中身を作る（省けば警告を出さない）。"""
    return CLI_TEMPLATE.format(text=text, config=config)


def place_cli(state_home: Path, version: str, source: str) -> Path:
    """取得済みの CLI として、偽の CLI を状態のフォルダへ配置し、バージョンのフォルダを返却する。"""
    folder = state_home / CLI_DIR / version
    script = folder / CLI_SCRIPT
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(source, encoding="utf-8")
    (folder / PACKAGE_JSON).write_text(DECLARED_PACKAGE, encoding="utf-8")
    return folder


def write_fake_npm(
    folder: Path, *, exit_code: int = 0, also: tuple[Path, ...] = (), package: str = DECLARED_PACKAGE, source: str = ""
) -> Path:
    """CLI を配置する偽の npm を folder に作り、folder を返却する。also は、一時のフォルダのほかに CLI を配置するフォルダ、source は CLI の中身（省けば警告を出さない）。"""
    folder.mkdir(parents=True, exist_ok=True)
    npm = folder / "npm"
    npm.write_text(
        NPM_TEMPLATE.format(
            python=sys.executable,
            record=str(folder / NPM_RECORD),
            exit_code=exit_code,
            also=[str(path) for path in also],
            script=CLI_SCRIPT.as_posix(),
            source=source or cli_source(),
            package_json=PACKAGE_JSON.as_posix(),
            package=package,
        ),
        encoding="utf-8",
    )
    npm.chmod(0o755)
    return folder


def path_with(folder: Path) -> str:
    """`PATH` の先頭に folder を加えた値を返却する。"""
    return os.pathsep.join((str(folder), os.environ.get("PATH", "")))


def npm_calls(folder: Path) -> list[list[str]]:
    """偽の npm が呼ばれた引数を、呼ばれた順に返却する（呼ばれていなければ空）。"""
    path = folder / NPM_RECORD
    if not path.is_file():
        return []
    return [as_strs(cast("object", json.loads(line))) for line in path.read_text(encoding="utf-8").splitlines()]
