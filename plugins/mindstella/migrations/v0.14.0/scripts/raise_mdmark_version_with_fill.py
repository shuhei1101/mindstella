"""設定の mdmark のバージョンが fill を持たないタグなら v0.17.0 へ書き換える（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import TypeGuard, cast

import yaml

# 書き換える設定（ワークスペースの直下からの相対パス）
SETTINGS_FILE = ".mindstella/config.yaml"

# 設定の mdmark.version のタグ（v{X}.{Y}.{Z}）の 3 つの整数を取り出す正規表現
TAG_PATTERN = re.compile(r"v([0-9]+)\.([0-9]+)\.([0-9]+)")

# このバージョン以前のタグを書き換える（ボードを要素の高さに収める <mdmark-view> の fill を持たない最後のタグ）
LAST_TAG_WITHOUT_FILL = (0, 16, 0)

# 書き換える先のタグ（fill を持つ最初のタグ）
FIRST_TAG_WITH_FILL = "v0.17.0"


def migrate(root: Path) -> tuple[list[str], list[str]]:
    """`fill` を持たない `mdmark.version` を `FIRST_TAG_WITH_FILL` へ書き換え、変えたファイルと書き換える前のタグの報告の行を返却する。"""
    path = root / SETTINGS_FILE
    # 設定を持たないワークスペースは何も変えない
    if not path.is_file():
        return [], []
    config = _load(path)
    if not _is_object_dict(config):
        return [], []
    mdmark = config.get("mdmark")
    if not _is_object_dict(mdmark):
        return [], []
    version = mdmark.get("version")
    # latest・fill を持つタグ・タグでない値は変えない（移し替え済みを含む）
    if not isinstance(version, str) or not _lacks_fill(version):
        return [], []
    # ほかのキーの並びは保つ
    mdmark["version"] = FIRST_TAG_WITH_FILL
    _replace(path, yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
    return [SETTINGS_FILE], [f"config.yaml: mdmark.version: {version}"]


def _lacks_fill(version: str) -> bool:
    """タグの 3 つの整数が `LAST_TAG_WITHOUT_FILL` 以下か。"""
    matched = TAG_PATTERN.fullmatch(version)
    if matched is None:
        return False
    major, minor, patch = (int(part) for part in matched.groups())
    return (major, minor, patch) <= LAST_TAG_WITHOUT_FILL


def _load(path: Path) -> object:
    """YAML を読み込む。読み込めなければ RuntimeError を送出する。"""
    try:
        return cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as error:
        raise RuntimeError(f"{path.name} を YAML として読めません") from error


def _replace(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。途中で失敗したら残った一時ファイルを削除する。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)
