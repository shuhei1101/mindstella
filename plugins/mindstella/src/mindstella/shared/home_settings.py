"""mindstella のホームの設定 `${XDG_CONFIG_HOME:-~/.config}/mindstella/settings.yaml` を読み込み、既定値を埋めた値を返却する。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import yaml

from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.store import is_dict
from mindstella.shared.workspace_rule import is_import_path

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

logger = logging.getLogger("mindstella.home_settings")

# 設定のファイルのフォルダとファイル名
_SETTINGS_DIR = "mindstella"
_SETTINGS_FILE = "settings.yaml"

# 同じフォルダに配置する、許可の一覧のファイル名
_ALLOWLIST_FILE = "allowed-operations.yaml"

# 待ちの上限のほかに知っているキー（マッピングを持つキーの、ドットでつないだ場所ごとに、その下に持つキー）
_BASE_KEYS: dict[str, tuple[str, ...]] = {
    "": ("claude_balancer", "account", "preview", "repository"),
    "claude_balancer": ("url",),
    "account": ("release_on_limit",),
    "preview": ("public_url",),
    "repository": ("path",),
}

# 待ちの上限の秒数を持つキー
_WAIT_KEY = "timeout_sec"


def _known_keys() -> dict[str, tuple[str, ...]]:
    """待ちの上限の名前を `.` で分けた場所を、ほかのキーに加えて返却する。"""
    keys = dict(_BASE_KEYS)
    for name in config_defaults.WAIT_NAMES:
        parent = ""
        for part in (*name.split("."), _WAIT_KEY):
            known = keys.get(parent, ())
            # 同じ概念の 2 つ目からは、上のキーが登録済み
            if part not in known:
                keys[parent] = (*known, part)
            parent = _joined(parent, part)
    return keys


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
    release_on_limit: bool = field(default_factory=lambda: config_defaults.defaults().release_on_limit)
    # preview.public_url の末尾の `/` を除いた値。キーが無ければ None（画面の URL はローカルのまま）
    public_url: str | None = None
    # repository.path の末尾の `/` を除いた値（`~` を展開しない）。キーが無ければ None（ワークスペースルールのリンクを配置しない）
    repository_path: str | None = None
    # 待ちの上限の名前 → 確定した秒数
    waits: Mapping[str, float] = field(default_factory=lambda: wait_limits.resolve({}))

    def public_host(self) -> str | None:
        """公開 URL のホスト名（ポートを除き小文字）を返却する。公開 URL が無ければ None。"""
        if self.public_url is None:
            return None
        hostname = urlsplit(self.public_url).hostname
        return None if hostname is None else hostname.lower()

    def query_url(self) -> str:
        """利用枠を問い合わせる claude-balancer の常駐の待ち受け先を返却する。"""
        return self.balancer_url or config_defaults.defaults().balancer_url


def home_settings_path(environ: Mapping[str, str]) -> Path:
    """ホームの設定のファイルの絶対パスを返却する。"""
    base = environ.get("XDG_CONFIG_HOME")
    # XDG_CONFIG_HOME があればその下、無ければホームの .config の下
    folder = Path(base) if base else Path(environ.get("HOME") or Path.home()) / ".config"
    return folder / _SETTINGS_DIR / _SETTINGS_FILE


def allowlist_path(environ: Mapping[str, str]) -> Path:
    """許可の一覧のファイルの絶対パスを返却する。ホームの設定と同じフォルダに配置する。"""
    return home_settings_path(environ).with_name(_ALLOWLIST_FILE)


def load_home_settings(path: Path, *, environ: Mapping[str, str] | None = None) -> HomeSettings:
    """ホームの設定を読み込む。ファイルが無ければ既定値を返却し、知らないキーは記録してスキップする。"""
    data = _read_mapping(path)
    _report_unknown(path, data, _known_keys())
    balancer = _section(path, data, "claude_balancer")
    account = _section(path, data, "account")
    preview = _section(path, data, "preview")
    repository = _section(path, data, "repository")
    return HomeSettings(
        balancer_url=_balancer_url(path, balancer.get("url")),
        release_on_limit=_release_on_limit(
            path, account.get("release_on_limit", config_defaults.defaults().release_on_limit)
        ),
        public_url=_public_url(path, preview.get("public_url")),
        repository_path=_repository_path(path, repository.get("path")),
        waits=_resolve_waits(path, data, config_defaults.WAIT_NAMES, environ),
    )


def load_wait(path: Path, name: str) -> dict[str, float]:
    """ホームの設定から指定した名前の待ちの上限のみを取り出し、既定値を埋めた全ての秒数を返却する。ほかのキーは検証しない。"""
    return _resolve_waits(path, _read_mapping(path), (name,), None)


def _read_mapping(path: Path) -> dict[str, object]:
    """設定のファイルの最上位のマッピングを返却する。ファイルが無いか空なら空のマッピング。"""
    # ファイルが無い: 全てのキーを既定値で扱う
    if not path.exists():
        return {}
    try:
        data = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as error:
        msg = f"{path}: YAML として読めません: {error}"
        raise InvalidSettingsError(msg) from error
    # 空のファイル: 既定値で扱う
    if data is None:
        return {}
    if not is_dict(data):
        msg = f"{path}: 最上位はキーと値のマッピングにしてください"
        raise InvalidSettingsError(msg)
    return data


def _resolve_waits(
    path: Path, data: dict[str, object], names: Iterable[str], environ: Mapping[str, str] | None
) -> dict[str, float]:
    """入れ子のキーから指定された待ちの上限を集め、全ての秒数を確定する。"""
    specified: dict[str, object] = {}
    for name in names:
        section = data
        parent = ""
        for part in name.split("."):
            section = _section(path, section, part, parent=parent)
            parent = _joined(parent, part)
        if _WAIT_KEY in section:
            specified[name] = section[_WAIT_KEY]
    try:
        return wait_limits.resolve(specified, environ)
    except wait_limits.WaitLimitError as error:
        msg = f"{path}: {error}"
        raise InvalidSettingsError(msg) from error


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


def _report_unknown(
    path: Path, data: dict[str, object], known: dict[str, tuple[str, ...]], parent: str = ""
) -> None:
    """知らないキーを 1 行ずつ警告で記録する。"""
    for key, value in data.items():
        place = _joined(parent, key)
        # 知らないキー（ドットを含む 1 つのキーを含む）
        if key not in known[parent]:
            logger.warning("%s: 知らないキーを読み飛ばします: %s", path, place)
        # 知っているキーの下のマッピングも確認する
        elif is_dict(value) and place in known:
            _report_unknown(path, value, known, place)
