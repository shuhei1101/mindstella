"""mdmark_tag.py（設定の mdmark のバージョンのタグの判定）の単体テスト。"""

from __future__ import annotations

import pytest

from mindstella.shared import mdmark_tag


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        pytest.param("v0.17.0", True, id="next-minor"),
        pytest.param("v0.16.1", True, id="next-patch"),
        pytest.param("v1.0.0", True, id="major"),
        pytest.param("v0.16.0", False, id="last-unsupported"),
        pytest.param("v0.13.0", False, id="older"),
        pytest.param("v0.9.10", False, id="numeric-not-string"),
        pytest.param("latest", False, id="latest"),
        pytest.param("0.17.0", False, id="without-v"),
    ],
)
def test_is_supported_tag(tag: str, *, expected: bool) -> None:
    """`v0.16.0` より後のタグのみを受け付ける（正常系）。"""
    # 実行・検証
    assert mdmark_tag.is_supported_tag(tag) is expected
