"""path_scope.py（パスの正規化と範囲の判定）の単体テスト。"""

from __future__ import annotations

import pytest

from mindstella.shared import path_scope


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param("/a/b/", "/a/b", id="trailing"),
        pytest.param("//a//b", "/a/b", id="double"),
        pytest.param("/a/./b/../c", "/a/c", id="parent"),
        pytest.param("/", "/", id="root"),
    ],
)
def test_normalized_path(path: str, expected: str) -> None:
    """重なった区切りと `.`・`..` を除く（正常系）。"""
    # 実行・検証
    assert path_scope.normalized_path(path) == expected


@pytest.mark.parametrize(
    ("path", "folder", "expected"),
    [
        pytest.param("/a/b", "/a", True, id="inside"),
        pytest.param("/a", "/a", True, id="same"),
        pytest.param("/ab", "/a", False, id="prefix"),
        pytest.param("/a", "/a/b", False, id="above"),
        pytest.param("/a", "/", True, id="root"),
    ],
)
def test_is_inside(path: str, folder: str, *, expected: bool) -> None:
    """フォルダ自体か中にあるかを判定する（正常系）。"""
    # 実行・検証
    assert path_scope.is_inside(path, folder) is expected


@pytest.mark.parametrize(
    ("path", "drive", "child"),
    [
        pytest.param("/mnt", True, False, id="mnt"),
        pytest.param("/mnt/c", True, True, id="letter"),
        pytest.param("/mnt/data", True, True, id="named"),
        pytest.param("/mnt/c/Users", False, True, id="letter-child"),
        pytest.param("/mnt/c/Users/u", False, False, id="letter-grandchild"),
        pytest.param("/mnt/data/a", False, False, id="named-child"),
        pytest.param("/media", True, False, id="media-root"),
        pytest.param("/media/u/usb", True, True, id="media"),
        pytest.param("/media/u/usb/a", False, True, id="media-child"),
        pytest.param("/run/media/u/usb", True, True, id="run-media"),
        pytest.param("/run/media/u/usb/a", False, True, id="run-media-child"),
        pytest.param("/Volumes/Disk", True, True, id="volumes"),
        pytest.param("/Volumes/Disk/a", False, True, id="volumes-child"),
        pytest.param("/System/Volumes/Data", True, True, id="system"),
        pytest.param("/System/Volumes/Data/a", False, True, id="system-child"),
        pytest.param("/home/u", False, False, id="home"),
        pytest.param("/mntx/c", False, False, id="prefix"),
    ],
)
def test_is_drive(path: str, drive: bool, child: bool) -> None:  # noqa: FBT001
    """ドライブ自体と、その直下のフォルダを分ける（正常系）。"""
    # 実行・検証
    assert path_scope.is_drive(path) is drive
    assert path_scope.is_drive_or_child(path) is child
