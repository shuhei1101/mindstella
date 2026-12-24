"""常駐サーバーの再起動の共通処理: この作業 PR に固有の、ワークスペースの設定の記録・書き戻し・確認。

プラグインの更新・再起動・切り戻しは、リポジトリの `reflection_restart.py` が行う。
PyYAML を import するため、各スクリプトは最初に enter_venv() でスキル専用の仮想環境の Python に切り替える。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, cast

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts"))

if TYPE_CHECKING:
    from reflection_restart import ReflectionWork

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"

# ワークスペースの設定と、記録のバージョンのファイル
CONFIG_FILE = Path(".mindstella") / "config.yaml"
VERSION_FILE = Path(".mindstella") / "mindstella-version.ini"

# 設定の mdmark のバージョンのうち、最新の develop を読み込む値
LATEST = "latest"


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

    return ReflectionWork(
        pr_number=1017,
        name="常駐サーバーの再起動",
        folder=Path(__file__).resolve().parent,
        snapshot=snapshot,
        restore=restore,
        verify=verify,
    )


def snapshot(workspace: Path) -> dict[str, str | None]:
    """切り戻しで書き戻す値（設定の mdmark のバージョンと、記録のバージョンのファイルの中身）を返却する。"""
    version = workspace / VERSION_FILE
    return {
        "mdmark": _mdmark_version(_load_config(workspace)),
        "version": version.read_text(encoding="utf-8") if version.is_file() else None,
    }


def restore(workspace: Path, kept: object) -> list[str]:
    """移し替えが書き換えた値を書き戻し、変えたファイルの名前を返却する。再起動の後にほかの操作で変わった値は残す。"""
    values = cast("dict[str, str | None]", kept)
    changed: list[str] = []
    # 1. 設定: 移し替えが書き換えるタグで、書き換えた先の値のままのときだけ戻す
    config = _load_config(workspace)
    before = values["mdmark"]
    if before is not None and _migrated_version(before) == _mdmark_version(config) != before:
        cast("dict[str, object]", config["mdmark"])["version"] = before
        _write(workspace / CONFIG_FILE, _dump(config))
        changed.append(CONFIG_FILE.name)
    # 2. 記録のバージョン: 当て終えた手順の数を、前のプラグインの数へ戻す
    path = workspace / VERSION_FILE
    version = values["version"]
    if version is not None and (not path.is_file() or path.read_text(encoding="utf-8") != version):
        _write(path, version)
        changed.append(VERSION_FILE.name)
    return changed


def verify(workspace: Path) -> str | None:
    """設定の mdmark のバージョンが、受け付けるタグか latest か未設定かを確認する。"""
    from mdmark_ref import is_supported_tag

    version = _mdmark_version(_load_config(workspace))
    if version is None or version == LATEST or is_supported_tag(version):
        return None
    return f"mdmark.version が、受け付けないタグ {version} のままです"


def _migrated_version(version: str) -> str:
    """移し替えの後の、設定の mdmark のバージョンを返却する。"""
    from mdmark_ref import is_supported_tag

    if version == LATEST or is_supported_tag(version):
        return version
    return "v0.17.0" if version == "v0.16.0" else LATEST


def _load_config(workspace: Path) -> dict[str, object]:
    """設定を読み込む。無ければ空の辞書を返却する。"""
    import yaml

    path = workspace / CONFIG_FILE
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    return cast("dict[str, object]", loaded or {})


def _dump(config: dict[str, object]) -> str:
    """キーの並びを保った YAML にする。"""
    import yaml

    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False)


def _mdmark_version(config: dict[str, object]) -> str | None:
    """設定の mdmark のバージョンを返却する。無ければ None。"""
    mdmark = config.get("mdmark")
    version = cast("dict[str, object]", mdmark).get("version") if isinstance(mdmark, dict) else None
    return version if isinstance(version, str) else None


def _write(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temp, path)
