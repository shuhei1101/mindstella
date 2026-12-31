"""バージョン（`v{メジャー}.{マイナー}.{パッチ}`）の解釈・比較・読み書き。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, override

from mindstella.shared.errors import SchemaMismatchError
from mindstella.shared.kinds import records_root
from mindstella.shared.plugin_paths import PLUGIN_ROOT
from mindstella.shared.store import VERSION_FILE, write_failed, write_temp

if TYPE_CHECKING:
    from pathlib import Path

# プラグインのバージョンを持つファイル
PLUGIN_VERSION_FILE = PLUGIN_ROOT / "version.ini"

# バージョンの文字列全体に適用する正規表現
VERSION_PATTERN = re.compile(r"v(\d+)\.(\d+)\.(\d+)")

# バージョンのファイルで、適用し終えた手順の数を持つ行の番号
_APPLIED_LINE_NUMBER = 2


@dataclass(frozen=True, slots=True, order=True)
class Version:
    """`v{メジャー}.{マイナー}.{パッチ}` の 3 つの整数。並びの比較はメジャー → マイナー → パッチの順。"""

    major: int
    minor: int
    patch: int

    @override
    def __str__(self) -> str:
        """`v{major}.{minor}.{patch}` の形式の文字列にする。"""
        return f"v{self.major}.{self.minor}.{self.patch}"


def parse_release_version(text: str) -> Version:
    """`v{メジャー}.{マイナー}.{パッチ}` の文字列をバージョンにする。"""
    matched = VERSION_PATTERN.fullmatch(text.strip())
    # バージョンの形式でない
    if matched is None:
        msg = f"版の形が違います: {text}（v{{メジャー}}.{{マイナー}}.{{パッチ}} で書いてください）"
        raise ValueError(msg)
    major, minor, patch = (int(part) for part in matched.groups())
    return Version(major, minor, patch)


def compare_versions(
    workspace: Version | None, plugin: Version
) -> Literal["older", "same", "newer"]:
    """ワークスペースのバージョンをプラグインのバージョンと比べる。バージョンを記録する前の形式（None）は古いものとして扱う。"""
    # バージョンを記録する前の形式か、プラグインより小さい
    if workspace is None or workspace < plugin:
        return "older"
    return "same" if workspace == plugin else "newer"


def read_workspace_version(root: Path) -> Version | None:
    """`.mindstella/mindstella-version.ini`（無ければ直下の `mindstella-version.ini`）の 1 行目をバージョンにする。どちらも無ければ None を返却する。"""
    path = records_root(root) / VERSION_FILE
    # 記録のフォルダに無い: v0.6.0 より前の配置先（直下）を読み込む
    if not path.exists():
        path = root / VERSION_FILE
    # バージョンのファイルが無い: バージョンを記録する前の形式
    if not path.exists():
        return None
    try:
        return parse_release_version(_first_line(path))
    except ValueError as error:
        raise SchemaMismatchError([f"{VERSION_FILE}: 1 行目: {error}"]) from error


def read_plugin_version(*, path: Path = PLUGIN_VERSION_FILE) -> Version:
    """プラグインのバージョンのファイルの 1 行目をバージョンにする。"""
    return parse_release_version(_first_line(path))


def read_applied_steps(root: Path) -> int | None:
    """バージョンのファイルの 2 行目を、そのバージョンの手順のうち適用し終えた数にする。読み込めなければ None（そのバージョンの手順をまだ適用していない）。"""
    path = records_root(root) / VERSION_FILE
    # 記録のフォルダに無い: v0.6.0 より前の配置先（直下）を読み込む
    if not path.exists():
        path = root / VERSION_FILE
    if not path.exists():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    # 2 行目が無い（2 行目を書き込む前の構造）
    if len(lines) < _APPLIED_LINE_NUMBER:
        return None
    text = lines[_APPLIED_LINE_NUMBER - 1].strip()
    # 0 以上の整数でない
    if not text.isdecimal():
        return None
    return int(text)


def write_workspace_version(root: Path, version: Version, *, applied: int) -> None:
    """`.mindstella/mindstella-version.ini` の 1 行目にバージョン、2 行目に適用し終えた手順の数を書き込む。"""
    target = records_root(root) / VERSION_FILE
    try:
        temp = write_temp(target, f"{version}\n{applied}\n")
    except OSError as error:
        raise write_failed(target, error) from error
    try:
        os.replace(temp, target)
    except OSError as error:
        # 置き換えられなかった一時ファイルは残さない
        temp.unlink(missing_ok=True)
        raise write_failed(target, error) from error


def _first_line(path: Path) -> str:
    """ファイルの 1 行目を返却する（空のファイルは空文字）。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[0] if lines else ""
