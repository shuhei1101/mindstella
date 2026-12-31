"""単体テストが共有する、コマンドの応答（値を object で持つ辞書）の値を型つきで取り出す補助。"""

from __future__ import annotations

from mindstella.shared import store


def rows(value: object) -> list[dict[str, object]]:
    """応答の値を辞書の並びとして返却する（辞書の並びでなければテストを失敗させる）。"""
    assert store.is_list(value)
    found = [entry for entry in value if store.is_dict(entry)]
    assert len(found) == len(value)
    return found


def row(value: object) -> dict[str, object]:
    """応答の値を辞書として返却する（辞書でなければテストを失敗させる）。"""
    assert store.is_dict(value)
    return value


def entries(value: object) -> list[object]:
    """応答の値を並びとして返却する（並びでなければテストを失敗させる）。"""
    assert store.is_list(value)
    return value
