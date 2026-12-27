"""mindstella のホームの設定 `${XDG_CONFIG_HOME:-~/.config}/mindstella/settings.yaml` を読み込み、既定値を埋めた値を返却する。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import yaml

from store import is_dict
from workspace_rule import is_import_path

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = logging.getLogger("mindstella.home_settings")

# claude_balancer.url が無いときに利用枠の見回りがつなぐ claude-balancer の常駐の待ち受け先
DEFAULT_BALANCER_URL = "http://127.0.0.1:8770"

# claude_input.paste.timeout_sec が無いときの、Claude Code への貼り付けの上限の秒数
DEFAULT_PASTE_TIMEOUT_SEC = 5.0

# claude_input.paste.timeout_sec に受ける最小と最大の秒数
PASTE_TIMEOUT_RANGE_SEC = (0.2, 20.0)

# claude_md.git.timeout_sec が無いときの、適用されている CLAUDE.md の Git の管理の判定の上限の秒数
DEFAULT_GIT_TIMEOUT_SEC = 5.0

# claude_md.git.timeout_sec に受ける最小と最大の秒数
GIT_TIMEOUT_RANGE_SEC = (2.0, 60.0)

# 設定のファイルのフォルダとファイル名
_SETTINGS_DIR = "mindstella"
_SETTINGS_FILE = "settings.yaml"

# 知っているキー（マッピングを持つキーの、ドットでつないだ場所ごとに、その下に持つキー）
_KNOWN_KEYS: dict[str, tuple[str, ...]] = {
    "": ("claude_balancer", "account", "preview", "repository", "claude_input", "claude_md"),
    "claude_balancer": ("url",),
    "account": ("release_on_limit",),
    "preview": ("public_url",),
    "repository": ("path",),
    "claude_input": ("paste",),
    "claude_input.paste": ("timeout_sec",),
    "claude_md": ("git",),
    "claude_md.git": ("timeout_sec",),
}

# claude_balancer.url に受けるスキーム
_URL_SCHEMES = ("http://", "https://")


class InvalidSettingsError(ValueError):
    """ホームの設定が読み込めないか値が誤っている。"""


@dataclass(frozen=True)
class HomeSettings:
    """読み込んだホームの設定。"""

    # claude_balancer.url。キーが無ければ None（ペインに CLAUDE_BALANCER_URL を引き渡さない）
    balancer_url: str | None = None
    # account.release_on_limit。指定したアカウントを利用上限・しきい値で解除するか
    release_on_limit: bool = True
    # preview.public_url の末尾の `/` を除いた値。キーが無ければ None（画面の URL はローカルのまま）
    public_url: str | None = None
    # repository.path の末尾の `/` を除いた値（`~` を展開しない）。キーが無ければ None（ワークスペースルールのリンクを配置しない）
    repository_path: str | None = None
    # claude_input.paste.timeout_sec。Claude Code への貼り付けを打ち切るまでの秒数
    paste_timeout_sec: float = DEFAULT_PASTE_TIMEOUT_SEC
    # claude_md.git.timeout_sec。適用されている CLAUDE.md の Git の管理の判定を打ち切るまでの秒数
    git_timeout_sec: float = DEFAULT_GIT_TIMEOUT_SEC

    def public_host(self) -> str | None:
        """公開 URL のホスト名（ポートを除き小文字）を返却する。公開 URL が無ければ None。"""
        if self.public_url is None:
            return None
        hostname = urlsplit(self.public_url).hostname
        return None if hostname is None else hostname.lower()

    def query_url(self) -> str:
        """利用枠を問い合わせる claude-balancer の常駐の待ち受け先を返却する。"""
        return self.balancer_url or DEFAULT_BALANCER_URL


def home_settings_path(environ: Mapping[str, str]) -> Path:
    """ホームの設定のファイルの絶対パスを返却する。"""
    base = environ.get("XDG_CONFIG_HOME")
    # XDG_CONFIG_HOME があればその下、無ければホームの .config の下
    folder = Path(base) if base else Path(environ.get("HOME") or Path.home()) / ".config"
    return folder / _SETTINGS_DIR / _SETTINGS_FILE


def load_home_settings(path: Path) -> HomeSettings:
    """ホームの設定を読み込む。ファイルが無ければ既定値を返却し、知らないキーは記録してスキップする。"""
    # ファイルが無い: 全てのキーを既定値で扱う
    if not path.exists():
        return HomeSettings()
    try:
        data = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as error:
        msg = f"{path}: YAML として読めません: {error}"
        raise InvalidSettingsError(msg) from error
    # 空のファイル: 既定値で扱う
    if data is None:
        return HomeSettings()
    if not is_dict(data):
        msg = f"{path}: 最上位はキーと値のマッピングにしてください"
        raise InvalidSettingsError(msg)
    _report_unknown(path, data)
    balancer = _section(path, data, "claude_balancer")
    account = _section(path, data, "account")
    preview = _section(path, data, "preview")
    repository = _section(path, data, "repository")
    paste = _section(path, _section(path, data, "claude_input"), "paste", parent="claude_input")
    git = _section(path, _section(path, data, "claude_md"), "git", parent="claude_md")
    return HomeSettings(
        balancer_url=_balancer_url(path, balancer.get("url")),
        release_on_limit=_release_on_limit(path, account.get("release_on_limit", True)),
        public_url=_public_url(path, preview.get("public_url")),
        repository_path=_repository_path(path, repository.get("path")),
        paste_timeout_sec=_seconds(
            path,
            "claude_input.paste.timeout_sec",
            paste.get("timeout_sec", DEFAULT_PASTE_TIMEOUT_SEC),
            PASTE_TIMEOUT_RANGE_SEC,
        ),
        git_timeout_sec=_seconds(
            path,
            "claude_md.git.timeout_sec",
            git.get("timeout_sec", DEFAULT_GIT_TIMEOUT_SEC),
            GIT_TIMEOUT_RANGE_SEC,
        ),
    )


def _section(path: Path, data: dict[str, object], key: str, *, parent: str = "") -> dict[str, object]:
    """キーの下のマッピングを返却する。無ければ空のマッピング。`parent` は、エラーに記載する上のキー。"""
    value = data.get(key)
    if value is None:
        return {}
    if not is_dict(value):
        msg = f"{path}: {_joined(parent, key)} はキーと値のマッピングにしてください"
        raise InvalidSettingsError(msg)
    return value


def _joined(parent: str, key: str) -> str:
    """上のキーとキーをドットでつなぐ。"""
    return f"{parent}.{key}" if parent else key


def _balancer_url(path: Path, value: object) -> str | None:
    """claude_balancer.url を検証して返却する。"""
    if value is None:
        return None
    if not isinstance(value, str) or not value.startswith(_URL_SCHEMES):
        msg = f"{path}: claude_balancer.url は http:// か https:// で始まる URL にしてください"
        raise InvalidSettingsError(msg)
    return value


def _public_url(path: Path, value: object) -> str | None:
    """preview.public_url を検証し、末尾の `/` を除いて返却する。"""
    if value is None:
        return None
    message = f"{path}: preview.public_url は http:// か https:// で始まり、パスを持たない URL にしてください"
    # 文字列でないか、スキームが違う
    if not isinstance(value, str) or not value.startswith(_URL_SCHEMES):
        raise InvalidSettingsError(message)
    base = value.rstrip("/")
    parts = urlsplit(base)
    # パス・クエリ・フラグメントを持つか、ホスト名が無い
    if parts.path or parts.query or parts.fragment or not parts.hostname:
        raise InvalidSettingsError(message)
    return base


def _repository_path(path: Path, value: object) -> str | None:
    """repository.path を検証し、末尾の `/` を除いて返却する。"""
    if value is None:
        return None
    if not isinstance(value, str) or not is_import_path(value):
        msg = f"{path}: repository.path は / か ~/ で始まり、空白と \\ を含まないパスにしてください"
        raise InvalidSettingsError(msg)
    return value.rstrip("/")


def _release_on_limit(path: Path, value: object) -> bool:
    """account.release_on_limit を検証して返却する。"""
    if not isinstance(value, bool):
        msg = f"{path}: account.release_on_limit は true か false にしてください"
        raise InvalidSettingsError(msg)
    return value


def _seconds(path: Path, key: str, value: object, limits: tuple[float, float]) -> float:
    """範囲の決まった秒数を検証して返却する。"""
    minimum, maximum = limits
    # bool は int の仲間なので除く。NaN はどの範囲にも入らない
    if isinstance(value, bool) or not isinstance(value, int | float) or not minimum <= value <= maximum:
        msg = f"{path}: {key} は {minimum:g} から {maximum:g} までの秒数にしてください"
        raise InvalidSettingsError(msg)
    return float(value)


def _report_unknown(path: Path, data: dict[str, object], parent: str = "") -> None:
    """知らないキーを 1 行ずつ警告で記録する。"""
    for key, value in data.items():
        place = _joined(parent, key)
        # 知らないキー（ドットを含む 1 つのキーを含む）
        if key not in _KNOWN_KEYS[parent]:
            logger.warning("%s: 知らないキーを読み飛ばします: %s", path, place)
        # 知っているキーの下のマッピングも確認する
        elif is_dict(value) and place in _KNOWN_KEYS:
            _report_unknown(path, value, place)
