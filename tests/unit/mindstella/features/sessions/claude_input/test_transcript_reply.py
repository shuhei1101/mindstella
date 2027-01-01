"""transcript_reply.py（会話の記録の最後の応答）の単体テスト。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions.claude_input import transcript_reply
from mindstella.features.sessions.claude_input.transcript_reply import LastReply

if TYPE_CHECKING:
    from pathlib import Path


def _reply(model: str, tokens: int, **changes: object) -> dict[str, object]:
    """使用量の合計が tokens + 30 になる、assistant の行を作る。"""
    usage = {
        "input_tokens": tokens,
        "cache_creation_input_tokens": 10,
        "cache_read_input_tokens": 20,
        "output_tokens": 999,
    }
    return {
        "type": "assistant",
        "effort": "high",
        "message": {"model": model, "usage": usage},
        **changes,
    }


def _write(tmp_path: Path, *rows: object) -> Path:
    """行を JSON にして、会話の記録を書き込む。"""
    path = tmp_path / "c1.jsonl"
    path.write_text(
        "".join(f"{json.dumps(row, ensure_ascii=False)}\n" for row in rows), encoding="utf-8"
    )
    return path


# 利用者の行と、最後の応答とみなさない行
USER = {"type": "user", "message": {"content": "assistant という文字を含む入力"}}
SIDECHAIN = _reply("claude-sonnet-5-6", 5, isSidechain=True)
SYNTHETIC = _reply("<synthetic>", 0)


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        pytest.param(
            [_reply("claude-haiku-5-5", 1), _reply("claude-opus-5-6[1m]", 100), USER],
            LastReply(model="claude-opus-5-6[1m]", effort="high", used_tokens=130),
            id="last",
        ),
        pytest.param(
            [_reply("claude-haiku-5-5", 1), SIDECHAIN, SYNTHETIC],
            LastReply(model="claude-haiku-5-5", effort="high", used_tokens=31),
            id="skipped_rows",
        ),
        pytest.param(
            [_reply("claude-haiku-5-5", 1, effort=None)],
            LastReply(model="claude-haiku-5-5", effort=None, used_tokens=31),
            id="no_effort",
        ),
        pytest.param([USER], None, id="no_reply"),
        pytest.param([_reply("claude-haiku-5-5", 1, message={"model": "m"})], None, id="no_usage"),
        pytest.param([], None, id="empty"),
    ],
)
def test_read_last_reply(tmp_path: Path, rows: list[object], expected: LastReply | None) -> None:
    """最後の応答の行から、モデル・エフォート・使用量の合計を求める（正常系）。"""
    # 準備
    path = _write(tmp_path, *rows)
    # 実行
    result = transcript_reply.read_last_reply(path)
    # 検証
    assert result == expected


def test_read_last_reply_when_far_from_end(tmp_path: Path) -> None:
    """応答の行が 1 回に読み込む大きさより前にあっても、上限までなら見つける（正常系）。"""
    # 準備
    path = _write(
        tmp_path, _reply("claude-haiku-5-5", 1), {"type": "user", "message": "あ" * 200_000}
    )
    # 実行
    result = transcript_reply.read_last_reply(path)
    # 検証
    assert result == LastReply(model="claude-haiku-5-5", effort="high", used_tokens=31)


def test_read_last_reply_when_over_limit(tmp_path: Path) -> None:
    """上限より前にある応答の行は参照しない（正常系）。"""
    # 準備
    path = _write(tmp_path, _reply("claude-haiku-5-5", 1), {"type": "user", "message": "x" * 5_000})
    # 実行
    result = transcript_reply.read_last_reply(path, limit_bytes=1_000)
    # 検証
    assert result is None


def test_read_last_reply_when_row_incomplete(tmp_path: Path) -> None:
    """書き込みの途中の行と、JSON でない行を飛ばす（正常系）。"""
    # 準備
    path = _write(tmp_path, _reply("claude-haiku-5-5", 1))
    with path.open("a", encoding="utf-8") as stream:
        stream.write('壊れた "assistant" の行\n{"type": "assistant", "mess')
    # 実行
    result = transcript_reply.read_last_reply(path)
    # 検証
    assert result == LastReply(model="claude-haiku-5-5", effort="high", used_tokens=31)


def test_read_last_reply_when_missing(tmp_path: Path) -> None:
    """ファイルが無ければ None（異常系）。"""
    # 実行
    result = transcript_reply.read_last_reply(tmp_path / "none.jsonl")
    # 検証
    assert result is None


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        pytest.param("claude-opus-5-6[1m]", "claude-opus-5-6", True, id="suffix"),
        pytest.param("claude-haiku-5-5", "claude-haiku-5-5", True, id="same"),
        pytest.param("claude-haiku-5-5", "claude-opus-5-6", False, id="different"),
    ],
)
def test_is_same_model(left: str, right: str, *, expected: bool) -> None:
    """末尾の角括弧を除いて比べる（正常系）。"""
    # 実行・検証
    assert transcript_reply.is_same_model(left, right) is expected
