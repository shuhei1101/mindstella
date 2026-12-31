"""yaml_cache.py（読み込んだ YAML の保持）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_list
from mindstella.shared.yaml_cache import YamlCache

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# 日時と入れ子の値を持つ YAML
NESTED_TEXT = "updated_at: 2026-12-28 05:00:00\nitems:\n  - id: D-1\n    tags: [a, b]\n"


class _CountingParse:
    """読み込んだ文字列を順に記録する、YAML の読み込み。"""

    def __init__(self) -> None:
        """空の記録で始める。"""
        self.texts: list[str] = []

    def __call__(self, text: str) -> object:
        """文字列を記録し、YAML として読み込む。"""
        self.texts.append(text)
        return cast("object", yaml.safe_load(text))


@pytest.mark.parametrize(
    ("first_path", "second_path", "expected_calls"),
    [
        pytest.param("held/a.yaml", "held/a.yaml", 1, id="same_path"),
        pytest.param("held/a.yaml", None, 1, id="second_without_path"),
        pytest.param("other/a.yaml", "other/a.yaml", 2, id="folder_not_held"),
        pytest.param(None, None, 2, id="without_path"),
    ],
)
def test_load_when_same_content(
    tmp_path: Path, first_path: str | None, second_path: str | None, expected_calls: int
) -> None:
    """同じ中身は 1 回のみ読み込む（正常系）。"""
    # 準備
    cache = YamlCache()
    cache.hold(tmp_path / "held")
    parse = _CountingParse()
    # 実行
    first = cache.load("id: D-1\n", parse, path=None if first_path is None else tmp_path / first_path)
    second = cache.load("id: D-1\n", parse, path=None if second_path is None else tmp_path / second_path)
    # 検証
    assert len(parse.texts) == expected_calls
    assert first == second == {"id": "D-1"}


def test_load_when_mutated(tmp_path: Path) -> None:
    """受け取った値の書き換えが、次に受け取る値に影響しない（正常系）。"""
    # 準備
    cache = YamlCache()
    cache.hold(tmp_path)
    path = tmp_path / "decisions.yaml"
    expected = cast("object", yaml.safe_load(NESTED_TEXT))
    # 実行
    first = as_dict(cache.load(NESTED_TEXT, yaml.safe_load, path=path))
    as_list(as_dict(as_list(first["items"])[0])["tags"]).append("1 回目の書き換え")
    second = as_dict(cache.load(NESTED_TEXT, yaml.safe_load, path=path))
    second_before = dict(second)
    second["items"] = []
    third = cache.load(NESTED_TEXT, yaml.safe_load, path=path)
    # 検証
    assert second_before == expected
    assert third == expected


def test_load_when_contents_exceeded(tmp_path: Path) -> None:
    """ファイルごとに直近の 2 つの中身のみを保持する（正常系）。"""
    # 準備
    cache = YamlCache()
    cache.hold(tmp_path)
    path = tmp_path / "decisions.yaml"
    cache.load("d", yaml.safe_load, path=tmp_path / "tasks.yaml")
    cache.load("a", yaml.safe_load, path=path)
    cache.load("b", yaml.safe_load, path=path)
    cache.load("c", yaml.safe_load, path=path)
    parse = _CountingParse()
    # 実行
    values = [
        cache.load("c", parse, path=path),
        cache.load("b", parse, path=path),
        cache.load("d", parse, path=tmp_path / "tasks.yaml"),
        cache.load("a", parse, path=path),
    ]
    # 検証
    assert values == ["c", "b", "d", "a"]
    assert parse.texts == ["a"]


def test_load_when_content_restored(tmp_path: Path) -> None:
    """中身を戻した場合も、今と前回の中身を保持する（正常系）。"""
    # 準備
    cache = YamlCache()
    cache.hold(tmp_path)
    path = tmp_path / "decisions.yaml"
    cache.load("a", yaml.safe_load, path=path)
    cache.load("b", yaml.safe_load, path=path)
    cache.load("a", yaml.safe_load, path=path)
    cache.load("b", yaml.safe_load)
    cache.load("c", yaml.safe_load, path=path)
    parse = _CountingParse()
    # 実行
    values = [cache.load("a", parse), cache.load("c", parse), cache.load("b", parse)]
    # 検証
    assert values == ["a", "c", "b"]
    assert parse.texts == ["b"]


def _broken_once() -> Callable[[str], object]:
    """1 回目は ValueError を送出し、2 回目からは値を返却する読み込みを作る。"""
    calls: list[str] = []

    def _parse(text: str) -> object:
        """呼ばれた回数で結果を変える。"""
        calls.append(text)
        if len(calls) == 1:
            msg = "読み込めません"
            raise ValueError(msg)
        return "値"

    return _parse


def test_load_when_broken(tmp_path: Path) -> None:
    """読み込めない中身は保持せず、例外をそのまま送出する（異常系）。"""
    # 準備
    cache = YamlCache()
    cache.hold(tmp_path)
    parse = _broken_once()
    # 実行・検証
    with pytest.raises(ValueError, match="読み込めません"):
        cache.load("a", parse, path=tmp_path / "decisions.yaml")
    assert cache.load("a", parse, path=tmp_path / "decisions.yaml") == "値"


def test_load_when_released_while_parsing(tmp_path: Path) -> None:
    """読み込みの途中で保持をやめた場合は保持しない（正常系）。"""
    # 準備
    cache = YamlCache()
    cache.hold(tmp_path)
    path = tmp_path / "decisions.yaml"
    parse = _CountingParse()

    def _releasing(text: str) -> object:
        """読み込みの途中で保持をやめる。"""
        cache.release(tmp_path)
        return parse(text)

    # 実行
    cache.load("a", _releasing, path=path)
    cache.hold(tmp_path)
    cache.load("a", parse, path=path)
    # 検証
    assert parse.texts == ["a", "a"]


def test_release(tmp_path: Path) -> None:
    """保持をやめると値を破棄し、その後は保持しない（正常系）。"""
    # 準備
    cache = YamlCache()
    released = tmp_path / "released" / "decisions.yaml"
    kept = tmp_path / "kept" / "decisions.yaml"
    cache.hold(released.parent)
    cache.hold(kept.parent)
    cache.load("a", yaml.safe_load, path=released)
    cache.load("b", yaml.safe_load, path=kept)
    parse = _CountingParse()
    # 実行
    cache.release(released.parent)
    cache.load("a", parse, path=released)
    cache.load("a", parse, path=released)
    cache.load("b", parse, path=kept)
    cache.load("b", parse, path=kept)
    # 検証
    assert parse.texts == ["a", "a"]
