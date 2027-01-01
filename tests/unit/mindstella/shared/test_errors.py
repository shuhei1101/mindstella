"""errors.py（ツールのエラーにする例外）の、許可の一覧の例外の単体テスト。"""

from __future__ import annotations

from pathlib import Path

from mindstella.shared.errors import (
    AllowedOperationNotFoundError,
    AllowlistInvalidError,
    InvalidAllowedOperationError,
)


def test_invalid_allowed_operation_error() -> None:
    """引数の名前・値・理由を示す（正常系）。"""
    # 実行
    error = InvalidAllowedOperationError("places[0].path", "/", "指定できない場所です")
    # 検証
    text = "\n".join([str(error), *error.lines])
    assert all(part in text for part in ("places[0].path", ": /", "指定できない場所です"))


def test_allowlist_invalid_error() -> None:
    """ファイルの絶対パスと、誤っている箇所を示す（正常系）。"""
    # 実行
    error = AllowlistInvalidError(Path("/c/allowed-operations.yaml"), "3 行目の誤り")
    # 検証
    assert "/c/allowed-operations.yaml" in str(error)
    assert "3 行目の誤り" in str(error)


def test_allowed_operation_not_found_error() -> None:
    """ID と、一覧を確認するツールを示す（正常系）。"""
    # 実行
    error = AllowedOperationNotFoundError("AO-00000001")
    # 検証
    assert "AO-00000001" in str(error)
    assert "allowed_operations" in str(error)
