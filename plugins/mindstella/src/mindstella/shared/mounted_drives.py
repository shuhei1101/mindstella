"""マウントされたドライブのパスかを判定する。"""

from __future__ import annotations


def is_drive(path: str) -> bool:
    """正規化した絶対パスが、マウントされたドライブ自体か、ドライブをまとめるフォルダ（`/mnt` など）かを返却する。"""
    raise NotImplementedError


def is_drive_or_child(path: str) -> bool:
    """正規化した絶対パスが、マウントされたドライブ自体か、その直下のフォルダかを返却する。"""
    raise NotImplementedError
