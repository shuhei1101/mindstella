"""設定の mdmark のバージョンが受け付けないタグなら latest へ戻す（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import TypeGuard

import yaml

# 書き換える設定（ワークスペースの直下からの相対パス）
SETTINGS_FILE = ".mindstella/config.yaml"

# 設定の mdmark.version のタグ（v{X}.{Y}.{Z}）の 3 つの整数を取り出す正規表現
TAG_PATTERN = re.compile(r"v([0-9]+)\.([0-9]+)\.([0-9]+)")

# このバージョン以前のタグを latest へ書き換える（画面が呼ぶ mount の 1 つのオブジェクトの引数を持たない最後のタグ）
LAST_UNSUPPORTED_TAG = (0, 15, 0)

# 受け付けないタグを書き換える値
LATEST = "latest"


def migrate(root: Path) -> tuple[list[str], list[str]]:
    """受け付けない `mdmark.version` を `latest` へ書き換え、変えたファイルと戻したタグの報告の行を返却する。"""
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
    # latest・受け付けるタグ・タグでない値は変えない（移し替え済みを含む）
    if not isinstance(version, str) or not _is_unsupported(version):
        return [], []
    # ほかのキーの並びは保つ
    mdmark["version"] = LATEST
    _replace(path, yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
    return [SETTINGS_FILE], [f"config.yaml: mdmark.version: {version}"]


def _is_unsupported(version: str) -> bool:
    """タグの 3 つの整数が `LAST_UNSUPPORTED_TAG` 以下か。"""
    matched = TAG_PATTERN.fullmatch(version)
    if matched is None:
        return False
    major, minor, patch = (int(part) for part in matched.groups())
    return (major, minor, patch) <= LAST_UNSUPPORTED_TAG


def _load(path: Path) -> object:
    """YAML を読み込む。読み込めなければ RuntimeError を送出する。"""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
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
