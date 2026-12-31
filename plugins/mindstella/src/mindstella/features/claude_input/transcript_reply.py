"""会話の記録の末尾から、最後の応答のモデル・エフォート・使用中のトークン数を求める。

会話の本文は返却せず、ログにも出さない。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from mindstella.shared.store import is_dict

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import BinaryIO

# 最後の応答の行を検索する、会話の記録の末尾からの大きさ
TAIL_LIMIT_BYTES = 1024 * 1024

# 末尾から 1 回に読み込む大きさ
_CHUNK_BYTES = 64 * 1024

# 応答の行の目印（JSON として読み込む行を絞る）
_REPLY_MARK = b'"assistant"'

# Claude Code が、API のエラーなどを応答の形で記録した行のモデル
_SYNTHETIC_MODEL = "<synthetic>"

# 使用中のトークン数に含める、usage の項目
_USED_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

# モデルの ID の末尾の角括弧
_MODEL_SUFFIX = re.compile(r"\[[^\]]*\]\Z")


@dataclass(frozen=True, slots=True, kw_only=True)
class LastReply:
    """会話の記録にある、最後の応答の値。"""

    # モデルの ID（角括弧の接尾辞を含めて、記録の値のまま）
    model: str
    # エフォート（モデルが対応していないか、記録に無ければ None）
    effort: str | None
    # 応答の時点で使用中のトークン数（入力とキャッシュの合計）
    used_tokens: int


def read_last_reply(path: Path, *, limit_bytes: int = TAIL_LIMIT_BYTES) -> LastReply | None:
    """末尾から分割して読み込み、最後の応答の行の値を返却する。上限までに見つからないか、ファイルを参照できなければ None。"""
    try:
        with path.open("rb") as stream:
            replies = (_reply_of(line) for line in _lines_from_end(stream, limit_bytes) if _REPLY_MARK in line)
            return next((reply for reply in replies if reply is not None), None)
    except OSError:
        return None


def is_same_model(left: str, right: str) -> bool:
    """末尾の角括弧（`[1m]` など）を除いて、同じモデルの ID かを返却する。"""
    return _MODEL_SUFFIX.sub("", left) == _MODEL_SUFFIX.sub("", right)


def _lines_from_end(stream: BinaryIO, limit_bytes: int) -> Iterator[bytes]:
    """末尾の行から順に、上限の範囲に全体がある行を返却する。"""
    end = stream.seek(0, os.SEEK_END)
    floor = max(0, end - limit_bytes)
    # まだ行の先頭が見つかっていない断片（後ろから順）
    pieces: list[bytes] = []
    while end > floor:
        start = max(floor, end - _CHUNK_BYTES)
        stream.seek(start)
        head, *lines = stream.read(end - start).split(b"\n")
        end = start
        # 改行が無い: 行の途中のため、前の部分を続けて読み込む
        if not lines:
            pieces.append(head)
            continue
        yield b"".join([lines[-1], *reversed(pieces)])
        yield from reversed(lines[:-1])
        pieces = [head]
    # 上限で切れた行は、先頭が無いため返却しない
    if floor == 0:
        yield b"".join(reversed(pieces))


def _reply_of(line: bytes) -> LastReply | None:
    """会話の記録の 1 行が、使用量を持つ本体の応答なら、その値を返却する。書き込みの途中の行とほかの行は None。"""
    try:
        row = cast("object", json.loads(line))
    except ValueError:
        return None
    if not is_dict(row) or row.get("type") != "assistant" or row.get("isSidechain") is True:
        return None
    message = row.get("message")
    if not is_dict(message):
        return None
    model, usage, effort = message.get("model"), message.get("usage"), row.get("effort")
    if not isinstance(model, str) or model == _SYNTHETIC_MODEL or not is_dict(usage):
        return None
    counts = [usage.get(key) for key in _USED_KEYS]
    return LastReply(
        model=model,
        effort=effort if isinstance(effort, str) else None,
        used_tokens=sum(count for count in counts if isinstance(count, int)),
    )
