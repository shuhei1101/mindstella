"""設定の固定の既定値を、プラグインの既定値のファイルから読み込み、検証した値を返却する。

依存が全て入る前のシステムの `python3` で起動するスクリプトも import するため、Python 3.8 で読み込める構文と標準ライブラリだけで記載する。
YAML のライブラリは、読み込む関数の中で import する。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

# 既定値のファイル（このファイルから見て `plugins/mindstella/config/defaults.yaml`）
DEFAULTS_FILE = Path(__file__).resolve().parents[3] / "config" / "defaults.yaml"

# 待ちの上限の名前（設定のキーから末尾の `.timeout_sec` を除いた値）
WAIT_NAMES = (
    "claude_input.paste",
    "claude_input.enter",
    "claude_input.confirm",
    "claude_input.response_start",
    "claude_input.stall",
    "claude_md.git",
    "tmux.command",
    "workspace.git",
    "workspace.backup",
    "session.ready",
    "session.response",
    "session.exit",
    "claude_balancer.query",
    "claude_balancer.release",
    "claude_config.lock",
    "mcp_reconnect.notice",
    "mcp_reconnect.result",
    "mcp_reconnect.panel",
    "migration.wait",
    "project_index.request",
    "transcriber.request",
    "transcriber.progress",
    "discord.send",
    "permission_dialog.judge",
    "permission_dialog.close",
    "permission_dialog.terminate",
    "preview.hook",
    "preview.library",
    "preview.file_check",
    "preview.post_reveal",
    "preview.recording",
    "mdmark.text_check",
    "mdmark.include_check",
    "mdmark.commit_check",
    "mdmark.node",
    "mdmark.install",
    "mdmark.version_wait",
    "npm_registry.request",
    "jsdelivr.request",
    "unread.lock",
    "hook.post",
    "hook.resume",
    "hook.prompt",
)

# 見回りの間隔の名前（間隔を上書きする環境変数）
WATCH_INTERVAL_NAMES = (
    "MINDSTELLA_CRASH_WATCH_INTERVAL",
    "MINDSTELLA_USAGE_WATCH_INTERVAL",
    "MINDSTELLA_REGISTRATION_WATCH_INTERVAL",
    "MINDSTELLA_INPUT_WATCH_INTERVAL",
    "MINDSTELLA_EXTERNAL_WATCH_INTERVAL",
)


class InvalidDefaultsError(ValueError):
    """既定値のファイルを読み込めないか、使用するキーが無いか、値の型が違う。"""


@dataclass(frozen=True)
class ConfigDefaults:
    """既定値のファイルから読み込んだ値。"""

    # 待ちの上限の名前 → 秒数（`WAIT_NAMES` の全て）
    waits: Mapping[str, float]
    # 見回りの間隔の名前 → 秒数（`WATCH_INTERVAL_NAMES` の全て）
    watch_intervals: Mapping[str, float]
    # claude_balancer.url。利用枠を問い合わせる claude-balancer の待ち受け先
    balancer_url: str
    # account.release_on_limit。指定したアカウントを利用上限・しきい値で解除するか
    release_on_limit: bool
    # PROJECT_INDEX_PORT。接続する project-index のポート
    project_index_port: int
    # MINDSTELLA_TRANSCRIBER。文字起こしの実装の名前
    transcriber: str
    # MINDSTELLA_TRANSCRIBER_URL。文字起こしのサービスの待ち受け先
    transcriber_url: str


def load_defaults(path: Path) -> ConfigDefaults:
    """既定値のファイルを読み込み、`ConfigDefaults` に使用するキーの有無と型を検証する。誤りがあれば、ファイルのパスと理由を持つ InvalidDefaultsError。使用しないキーは検証せずに無視する。"""
    raise NotImplementedError


@lru_cache(maxsize=None)
def defaults() -> ConfigDefaults:
    """`DEFAULTS_FILE` の既定値を返却する。最初の呼び出しで読み込み、以降は同じ値を返却する。"""
    raise NotImplementedError
