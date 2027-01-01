"""設定の固定の既定値を、プラグインの既定値のファイルから読み込み、検証した値を返却する。

依存が全て入る前のシステムの `python3` で起動するスクリプトも import するため、Python 3.8 で読み込める構文と標準ライブラリだけで記載する。
YAML のライブラリは、読み込む関数の中で import する。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, cast

from mindstella.shared.plugin_paths import PLUGIN_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

# 既定値のファイル
DEFAULTS_FILE = PLUGIN_ROOT / "config" / "defaults.yaml"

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
    "local_service.connect",
    "project_index.request",
    "transcriber.request",
    "transcriber.progress",
    "discord.send",
    "permission_dialog.unanswered",
    "permission_dialog.judge",
    "permission_dialog.search",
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
    "MINDSTELLA_ACTIVITY_WATCH_INTERVAL",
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
    # api_error_resume.wait.initial_sec。API のエラーで途切れた応答を、最初に再開するまでの秒数
    resume_initial_wait_sec: float
    # api_error_resume.attempts.max。続けて失敗する間に、再開の文を届ける回数の上限
    resume_max_attempts: int
    # PROJECT_INDEX_PORT。接続する project-index のポート
    project_index_port: int
    # MINDSTELLA_TRANSCRIBER。文字起こしの実装の名前
    transcriber: str
    # MINDSTELLA_TRANSCRIBER_URL。文字起こしのサービスの待ち受け先
    transcriber_url: str


def load_defaults(path: Path) -> ConfigDefaults:
    """既定値のファイルを読み込み、`ConfigDefaults` に使用するキーの有無と型を検証する。誤りがあれば、ファイルのパスと理由を持つ InvalidDefaultsError。使用しないキーは検証せずに無視する。"""
    data = _read_yaml(path)
    return ConfigDefaults(
        waits={name: _number(path, data, f"{name}.timeout_sec") for name in WAIT_NAMES},
        watch_intervals={name: _number(path, data, name) for name in WATCH_INTERVAL_NAMES},
        balancer_url=_text(path, data, "claude_balancer.url"),
        release_on_limit=_flag(path, data, "account.release_on_limit"),
        resume_initial_wait_sec=_number(path, data, "api_error_resume.wait.initial_sec"),
        resume_max_attempts=_integer(path, data, "api_error_resume.attempts.max"),
        project_index_port=_integer(path, data, "PROJECT_INDEX_PORT"),
        transcriber=_text(path, data, "MINDSTELLA_TRANSCRIBER"),
        transcriber_url=_text(path, data, "MINDSTELLA_TRANSCRIBER_URL"),
    )


@lru_cache(maxsize=1)
def defaults() -> ConfigDefaults:
    """`DEFAULTS_FILE` の既定値を返却する。最初の呼び出しで読み込み、以降は同じ値を返却する。"""
    return load_defaults(DEFAULTS_FILE)


def _read_yaml(path: Path) -> object:
    """ファイルを YAML として読み込む。"""
    import yaml

    try:
        return cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        msg = f"{path}: YAML として読み込めません: {error}"
        raise InvalidDefaultsError(msg) from error


def _value(data: object, key: str) -> object:
    """ドットでつないだキーの値を返却する。無ければ None。"""
    for part in key.split("."):
        if not isinstance(data, dict):
            return None
        data = cast("dict[str, object]", data).get(part)
    return data


def _number(path: Path, data: object, key: str) -> float:
    """数値のキーを返却する。"""
    value = _value(data, key)
    # bool は int の仲間なので除く
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _invalid(path, key, "数値")
    return float(value)


def _integer(path: Path, data: object, key: str) -> int:
    """整数のキーを返却する。"""
    value = _value(data, key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _invalid(path, key, "整数")
    return value


def _text(path: Path, data: object, key: str) -> str:
    """文字列のキーを返却する。"""
    value = _value(data, key)
    if not isinstance(value, str):
        raise _invalid(path, key, "文字列")
    return value


def _flag(path: Path, data: object, key: str) -> bool:
    """真偽値のキーを返却する。"""
    value = _value(data, key)
    if not isinstance(value, bool):
        raise _invalid(path, key, "true か false")
    return value


def _invalid(path: Path, key: str, expected: str) -> InvalidDefaultsError:
    """キーが無いか、値の型が違う場合の例外を作る。"""
    return InvalidDefaultsError(f"{path}: {key} が無いか、{expected}ではありません")
