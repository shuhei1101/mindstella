"""API のエラーからの自動の再開の、待ち時間・上限・再開の文を定める。

出来事の受け取りと見回りの両方が参照するため、セッションの管理には依存しない。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from mindstella.features.sessions import resume
from mindstella.shared import config_defaults
from mindstella.shared.plugin_paths import PROMPTS_DIR

if TYPE_CHECKING:
    from collections.abc import Mapping

# 最初の待ち時間を上書きする環境変数
INITIAL_WAIT_ENV = "MINDSTELLA_API_ERROR_RESUME_INITIAL_WAIT"

# 再開の回数の上限を上書きする環境変数
MAX_ATTEMPTS_ENV = "MINDSTELLA_API_ERROR_RESUME_MAX_ATTEMPTS"

# 待ち時間に加えるジッターの割合の上限
JITTER_RATIO = 0.2

# 再開の文のプロンプトファイル
PROMPT_FILE = PROMPTS_DIR / "session-resume.yaml"


@dataclass(frozen=True, slots=True, kw_only=True)
class ResumeLimits:
    """自動の再開の待ち時間と回数の上限。"""

    # 最初の再開までの秒数
    initial_wait_sec: float
    # 続けて失敗する間に、再開の文を届ける回数の上限
    max_attempts: int


def resume_limits(environ: Mapping[str, str]) -> ResumeLimits:
    """待ち時間と上限を返却する。環境変数があればその値、無ければ既定値にする。"""
    values = config_defaults.defaults()
    return ResumeLimits(
        initial_wait_sec=float(environ.get(INITIAL_WAIT_ENV) or values.resume_initial_wait_sec),
        max_attempts=int(environ.get(MAX_ATTEMPTS_ENV) or values.resume_max_attempts),
    )


@lru_cache(maxsize=1)
def resume_message() -> str:
    """改行を含まない 1 行の再開の文を返却する。最初の呼び出しで描き、以降は同じ文を返却する。"""
    return resume.render_context({}, prompt_file=PROMPT_FILE)


def resume_wait(limits: ResumeLimits, resume_count: int, *, jitter: float) -> float:
    """次の再開までの秒数を返却する。`jitter` は 0 以上 JITTER_RATIO 未満の割合。"""
    return limits.initial_wait_sec * 2.0**resume_count * (1 + jitter)
