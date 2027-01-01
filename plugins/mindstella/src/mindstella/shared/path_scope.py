"""絶対パスの正規化と、フォルダの中か・マウントされたドライブかの判定をする。シンボリックリンクは解決しない。"""

from __future__ import annotations

import os
import re

# マウントされたドライブ自体と、ドライブをまとめるフォルダ
_DRIVE = re.compile(
    r"^(?:/mnt(?:/[^/]+)?|/media(?:/[^/]+){0,2}|/run/media(?:/[^/]+){0,2}"
    r"|/Volumes(?:/[^/]+)?|/System/Volumes(?:/[^/]+)?)$"
)

# マウントされたドライブのパスと、その直下のフォルダ
_DRIVE_OR_CHILD = re.compile(
    r"^(?:/Volumes(?:/[^/]+){1,2}|/System/Volumes(?:/[^/]+){0,2}|/media(?:/[^/]+){1,3}"
    r"|/run/media(?:/[^/]+){0,3}|/mnt/[^/]+|/mnt/[A-Za-z]/[^/]+)$"
)


def normalized_path(path: str) -> str:
    """末尾の `/`・重なった `/`（先頭を含む）・`.`・`..` を除く。"""
    normalized = os.path.normpath(path)
    # POSIX は先頭の `//` を残す
    return normalized[1:] if normalized.startswith("//") else normalized


def is_inside(path: str, folder: str) -> bool:
    """正規化した絶対パスが、フォルダ自体か、その中にあるかを返却する。"""
    return path == folder or path.startswith(f"{folder.rstrip('/')}/")


def is_drive(path: str) -> bool:
    """正規化した絶対パスが、マウントされたドライブ自体か、ドライブをまとめるフォルダ（`/mnt` など）かを返却する。"""
    return _DRIVE.match(path) is not None


def is_drive_or_child(path: str) -> bool:
    """正規化した絶対パスが、マウントされたドライブ自体か、その直下のフォルダかを返却する。"""
    return _DRIVE_OR_CHILD.match(path) is not None
