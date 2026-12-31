"""会話の記録の末尾から、最後の応答のモデル・エフォート・使用中のトークン数を求める。

会話の本文は返却せず、ログにも出さない。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# 最後の応答の行を検索する、会話の記録の末尾からの大きさ
TAIL_LIMIT_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True, kw_only=True)
class LastReply:
    """会話の記録にある、最後の応答の値。"""

    # モデルの ID（角括弧の接尾辞を含めて、記録の値のまま）
    model: str
    # エフォート（モデルが対応していないか、記録に無ければ None）
    effort: str | None
    # 応答の時点で使用中のトークン数（入力とキャッシュの合計）
    used_tokens: int


def find_transcript(config_dir: Path, claude_session_id: str) -> Path | None:
    """設定のフォルダから、Claude Code の session_id の会話の記録を検索する。サブエージェントの記録は含めない。無ければ None。"""
    raise NotImplementedError


def read_last_reply(path: Path, *, limit_bytes: int = TAIL_LIMIT_BYTES) -> LastReply | None:
    """末尾から分割して読み込み、最後の応答の行の値を返却する。上限までに見つからないか、ファイルを参照できなければ None。"""
    raise NotImplementedError


def is_same_model(left: str, right: str) -> bool:
    """末尾の角括弧（`[1m]` など）を除いて、同じモデルの ID かを返却する。"""
    raise NotImplementedError
