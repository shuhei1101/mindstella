"""絶対パスの正規化と、フォルダの中か・マウントされたドライブかの判定をする。シンボリックリンクは解決しない。"""

from __future__ import annotations


def normalized_path(path: str) -> str:
    """末尾の `/`・重なった `/`（先頭を含む）・`.`・`..` を除く。"""
    raise NotImplementedError


def is_inside(path: str, folder: str) -> bool:
    """正規化した絶対パスが、フォルダ自体か、その中にあるかを返却する。"""
    raise NotImplementedError


def is_drive(path: str) -> bool:
    """正規化した絶対パスが、マウントされたドライブ自体か、ドライブをまとめるフォルダ（`/mnt` など）かを返却する。"""
    raise NotImplementedError


def is_drive_or_child(path: str) -> bool:
    """正規化した絶対パスが、マウントされたドライブ自体か、その直下のフォルダかを返却する。"""
    raise NotImplementedError
