"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
この作業に固有の処理は、記録の向け先（target）の値と記録のバージョンの、書き戻しと確認のみを持つ。
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, cast

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない場合がある）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts"))

if TYPE_CHECKING:
    from reflection_restart import ReflectionWork

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"

# 移し替えの手順 15〜18 が向け先の値を書き換える記録のファイルと、記録のバージョンのファイル
TARGET_FILES = tuple(Path(".mindstella") / name for name in ("comments.yaml", "drafts.yaml", "edits.yaml", "threads.yaml"))
VERSION_FILE = Path(".mindstella") / "mindstella-version.ini"

# 向け先の値（移し替えの前と後）
BEFORE = "local-rule"
AFTER = "workspace-rule"


def enter_venv() -> None:
    """スキル専用の仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す。無ければ終了コード 1。"""
    if Path(sys.prefix) == VENV_PYTHON.parent.parent:
        return
    if not VENV_PYTHON.is_file():
        print("前提確認: failed")
        sys.exit(f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}")
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])


def load_work() -> ReflectionWork:
    """この反映作業を返却する。"""
    from reflection_restart import ReflectionWork

    return ReflectionWork(pr_number=1070, name="常駐サーバーの再起動", folder=Path(__file__).resolve().parent, snapshot=snapshot, restore=restore, verify=verify)


def snapshot(workspace: Path) -> dict[str, str | None]:
    """切り戻しで書き戻す値（記録のバージョンのファイルの中身）を返却する。"""
    version = workspace / VERSION_FILE
    return {"version": version.read_text(encoding="utf-8") if version.is_file() else None}


def restore(workspace: Path, kept: object) -> list[str]:
    """向け先の値と記録のバージョンを前のプラグインの値へ戻し、変えたファイルの名前を返却する。再起動の後に作られた記録も対象にする。"""
    changed: list[str] = []
    # 1. 向け先: 前のプラグインは移し替えの後の値を扱えないため、全ての記録の値を戻す
    for name in TARGET_FILES:
        path = workspace / name
        count = _count_targets(path, AFTER)
        if count == 0:
            continue
        text, replaced = re.subn(rf"^((?:- |  )target: ){AFTER}$", rf"\g<1>{BEFORE}", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
        # 本文の中の同じ文字列を書き換えないよう、項目の数と一致することを確認する
        if replaced != count:
            msg = f"{path} の target の行 {replaced} 行が、項目 {count} 件と一致しません"
            raise ValueError(msg)
        _write(path, text)
        changed.append(path.name)
    # 2. 記録のバージョン: 当て終えた手順の数を、前のプラグインの数へ戻す
    path = workspace / VERSION_FILE
    version = cast("dict[str, str | None]", kept)["version"]
    if version is not None and (not path.is_file() or path.read_text(encoding="utf-8") != version):
        _write(path, version)
        changed.append(path.name)
    return changed


def verify(workspace: Path) -> str | None:
    """向け先が移し替えの前の値のままの記録が無いことを確認する。"""
    remaining = [f"{name.name} に {count} 件" for name in TARGET_FILES if (count := _count_targets(workspace / name, BEFORE))]
    return f"target が {BEFORE} の記録が残っています: {'・'.join(remaining)}" if remaining else None


def _count_targets(path: Path, value: str) -> int:
    """記録のファイルの項目のうち、向け先が value の件数を返却する。ファイルが無ければ 0。"""
    import yaml

    if not path.is_file():
        return 0
    loaded = cast("dict[str, list[dict[str, object]]] | None", yaml.load(path.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)))  # noqa: S506 - SafeLoader のみを使用する
    return sum(item.get("target") == value for item in (loaded or {}).get("items") or [])


def _write(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temp, path)
