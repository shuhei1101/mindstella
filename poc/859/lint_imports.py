"""PoC #860: __init__.py を持たない scripts を import-linter で検査する。

一時フォルダに `{モジュール名}/__init__.py` のシンボリックリンクを作り、
その一時フォルダを PYTHONPATH に入れて lint-imports を実行する。
root_packages と scripts/*.py が食い違うときは lint-imports を呼ばずに終了コード 2 で止まる。
"""

import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "plugins/mindstella/skills/mindmap/scripts"


def main() -> int:
    modules = sorted(p.stem for p in SCRIPTS.glob("*.py"))
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    roots = sorted(config["tool"]["importlinter"]["root_packages"])
    missing = sorted(set(modules) - set(roots))
    extra = sorted(set(roots) - set(modules))
    if missing or extra:
        print(f"root_packages と scripts/*.py が食い違います: 無い={missing} 余分={extra}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="lint-imports-") as tmp:
        for name in modules:
            package = Path(tmp) / name
            package.mkdir()
            (package / "__init__.py").symlink_to(SCRIPTS / f"{name}.py")
        env = {**os.environ, "PYTHONPATH": tmp}
        return subprocess.run(["lint-imports", *sys.argv[1:]], cwd=ROOT, env=env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
