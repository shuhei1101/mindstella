"""config_defaults.py（設定の固定の既定値の読み込み）と、配布する既定値のファイルの単体テスト。"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts
from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.config_defaults import (
    DEFAULTS_FILE,
    WAIT_NAMES,
    WATCH_INTERVAL_NAMES,
    ConfigDefaults,
    InvalidDefaultsError,
    defaults,
)
from mindstella.shared.ports import MINDSTELLA_DEFAULT_PORT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

# リポジトリの直下（tests/unit/mindstella/shared の 4 つ上）と、プラグイン・ソースコードのフォルダ
REPO_ROOT = Path(__file__).resolve().parents[4]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "mindstella"
SOURCE_DIR = PLUGIN_ROOT / "src"


def _content() -> dict[str, object]:
    """全てのキーを持つ既定値のファイルの中身を返却する。待ちの上限は 20 秒、見回りの間隔は 5 秒にする。"""
    data: dict[str, object] = {
        "claude_balancer": {"url": "http://127.0.0.1:9001"},
        "account": {"release_on_limit": False},
        "api_error_resume": {"wait": {"initial_sec": 30}, "attempts": {"max": 3}},
        "PROJECT_INDEX_PORT": 9002,
        "MINDSTELLA_TRANSCRIBER": "fake",
        "MINDSTELLA_TRANSCRIBER_URL": "http://127.0.0.1:9003",
        **dict.fromkeys(WATCH_INTERVAL_NAMES, 5),
    }
    for name in WAIT_NAMES:
        group, item = name.split(".")
        as_dict(data.setdefault(group, {}))[item] = {"timeout_sec": 20}
    return data


def _write(folder: Path, data: object) -> Path:
    """中身を YAML で書き込み、ファイルのパスを返却する。"""
    path = folder / "defaults.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _flat_keys(data: dict[str, object], parent: str = "") -> Iterator[str]:
    """入れ子のキーを、ドットでつないで返却する。"""
    for key, value in data.items():
        if isinstance(value, dict):
            yield from _flat_keys(as_dict(cast("object", value)), f"{parent}{key}.")
        else:
            yield f"{parent}{key}"


def _shipped() -> dict[str, object]:
    """配布する既定値のファイルの中身を返却する。"""
    return as_dict(cast("object", yaml.safe_load(DEFAULTS_FILE.read_text(encoding="utf-8"))))


def test_load_defaults(tmp_path: Path) -> None:
    """全ての項目を読み込み、使用しないキーを無視する（正常系）。"""
    # 準備
    path = _write(tmp_path, {**_content(), "MINDSTELLA_PORT": "abc", "unknown": 1})
    # 実行
    result = config_defaults.load_defaults(path)
    # 検証
    assert result == ConfigDefaults(
        waits=dict.fromkeys(WAIT_NAMES, 20.0),
        watch_intervals=dict.fromkeys(WATCH_INTERVAL_NAMES, 5.0),
        balancer_url="http://127.0.0.1:9001",
        release_on_limit=False,
        resume_initial_wait_sec=30.0,
        resume_max_attempts=3,
        project_index_port=9002,
        transcriber="fake",
        transcriber_url="http://127.0.0.1:9003",
    )


def _without(key: str) -> dict[str, object]:
    """最上位のキーを除いた中身を返却する。"""
    return {name: value for name, value in _content().items() if name != key}


@pytest.mark.parametrize(
    ("make", "key"),
    [
        pytest.param(lambda: _without("tmux"), "tmux.command.timeout_sec", id="wait_missing"),
        pytest.param(lambda: {**_content(), "tmux": 10}, "tmux.command.timeout_sec", id="wait_not_mapping"),
        pytest.param(
            lambda: {**_content(), "tmux": {"command": {"timeout_sec": "10"}}},
            "tmux.command.timeout_sec",
            id="wait_string",
        ),
        pytest.param(
            lambda: {**_content(), "tmux": {"command": {"timeout_sec": True}}},
            "tmux.command.timeout_sec",
            id="wait_bool",
        ),
        pytest.param(
            lambda: _without("MINDSTELLA_CRASH_WATCH_INTERVAL"), "MINDSTELLA_CRASH_WATCH_INTERVAL", id="interval_missing"
        ),
        pytest.param(
            lambda: {**_content(), "claude_balancer": {**as_dict(_content()["claude_balancer"]), "url": 1}},
            "claude_balancer.url",
            id="url_number",
        ),
        pytest.param(
            lambda: {**_content(), "account": {"release_on_limit": "true"}}, "account.release_on_limit", id="bool_string"
        ),
        pytest.param(
            lambda: {**_content(), "api_error_resume": {"attempts": {"max": 3}}},
            "api_error_resume.wait.initial_sec",
            id="resume_wait_missing",
        ),
        pytest.param(
            lambda: {**_content(), "api_error_resume": {"wait": {"initial_sec": 30}, "attempts": {"max": 2.5}}},
            "api_error_resume.attempts.max",
            id="resume_attempts_float",
        ),
        pytest.param(lambda: {**_content(), "PROJECT_INDEX_PORT": "9002"}, "PROJECT_INDEX_PORT", id="port_string"),
        pytest.param(lambda: {**_content(), "PROJECT_INDEX_PORT": True}, "PROJECT_INDEX_PORT", id="port_bool"),
        pytest.param(lambda: _without("MINDSTELLA_TRANSCRIBER"), "MINDSTELLA_TRANSCRIBER", id="transcriber_missing"),
        pytest.param(
            lambda: _without("MINDSTELLA_TRANSCRIBER_URL"), "MINDSTELLA_TRANSCRIBER_URL", id="transcriber_url_missing"
        ),
    ],
)
def test_load_defaults_when_key_invalid(make: Callable[[], dict[str, object]], key: str, tmp_path: Path) -> None:
    """使用するキーが無いか型が違えば、ファイルとキーを示して断る（異常系）。"""
    # 準備
    path = _write(tmp_path, make())
    # 実行・検証
    with pytest.raises(InvalidDefaultsError, match=rf"{re.escape(str(path))}: {re.escape(key)} "):
        config_defaults.load_defaults(path)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("tmux: [\n", id="syntax_error"),
        pytest.param("- 1\n", id="not_mapping"),
        pytest.param("", id="empty"),
    ],
)
def test_load_defaults_when_file_broken(text: str, tmp_path: Path) -> None:
    """YAML のマッピングとして読み込めなければ、ファイルを示して断る（異常系）。"""
    # 準備
    path = tmp_path / "defaults.yaml"
    path.write_text(text, encoding="utf-8")
    # 実行・検証
    with pytest.raises(InvalidDefaultsError, match=re.escape(str(path))):
        config_defaults.load_defaults(path)


def test_load_defaults_when_file_missing(tmp_path: Path) -> None:
    """ファイルが無ければ、ファイルを示して断る（異常系）。"""
    # 準備
    path = tmp_path / "defaults.yaml"
    # 実行・検証
    with pytest.raises(InvalidDefaultsError, match=re.escape(str(path))):
        config_defaults.load_defaults(path)


def test_defaults() -> None:
    """配布するファイルを読み込み、2 回目は同じ値を返却する（正常系）。"""
    # 実行
    first = defaults()
    second = defaults()
    # 検証
    assert first == config_defaults.load_defaults(DEFAULTS_FILE)
    assert second is first


def test_import_without_yaml() -> None:
    """待ちの上限のモジュールを import しても、YAML のライブラリを読み込まない（正常系）。"""
    # 準備
    code = (
        "import sys; from mindstella.shared import wait_limits; "
        "wait_limits.env_sec({}, 'MINDSTELLA_GIT_TIMEOUT'); print('yaml' in sys.modules)"
    )
    # 実行
    completed = subprocess.run(
        [sys.executable, "-c", code], cwd=SOURCE_DIR, capture_output=True, text=True, check=True, timeout=60
    )
    # 検証
    assert completed.stdout.strip() == "False"


def test_shipped_keys() -> None:
    """設定の設計書が既定値のファイルを指すキーと、ファイルのキーが一致する（正常系）。"""
    # 準備
    design = as_dict(
        cast("object", yaml.safe_load((REPO_ROOT / "docs/config/CFG-489-1.yaml").read_text(encoding="utf-8")))
    )
    expected = sorted(
        str(item["key"])
        for item in as_dicts(design["settings"])
        if item["file"] == "plugins/mindstella/config/defaults.yaml"
    )
    # 実行
    result = sorted(_flat_keys(_shipped()))
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    "name",
    [
        "MINDSTELLA_SERVER_STATUS_TIMEOUT",
        "MINDSTELLA_SERVER_START_TIMEOUT",
        "MINDSTELLA_SERVER_STOP_TIMEOUT",
        "MINDSTELLA_GIT_TIMEOUT",
        "MINDSTELLA_PYTHON_PROBE_TIMEOUT",
    ],
)
def test_shipped_env_waits(name: str) -> None:
    """起動スクリプトが定数で持つ待ちの上限が、ファイルの値と一致する（正常系）。"""
    # 実行
    result = _shipped()[name]
    # 検証
    assert result == wait_limits.ENV_WAITS[name]


@pytest.mark.parametrize(
    ("name", "env_name"),
    [
        ("hook.post", "MINDSTELLA_HOOK_POST_TIMEOUT"),
        ("hook.resume", "MINDSTELLA_HOOK_RESUME_TIMEOUT"),
        ("hook.prompt", "MINDSTELLA_HOOK_PROMPT_TIMEOUT"),
    ],
)
def test_shipped_hook_waits(name: str, env_name: str) -> None:
    """フックが定数で持つ待ちの上限が、ファイルの値と一致する（正常系）。"""
    # 実行
    result = config_defaults.load_defaults(DEFAULTS_FILE).waits[name]
    # 検証
    assert result == wait_limits.ENV_WAITS[env_name]


@pytest.mark.parametrize(
    ("file", "pattern"),
    [
        pytest.param(".mcp.json", r"\$\{MINDSTELLA_PORT:-(\d+)\}", id="mcp_json"),
        pytest.param("bin/mindstella", r"MINDSTELLA_PORT +.*既定は (\d+)", id="bin"),
        pytest.param("README.md", r"`127\.0\.0\.1:(\d+)`。`MINDSTELLA_PORT`", id="readme"),
    ],
)
def test_shipped_port(file: str, pattern: str) -> None:
    """常駐サーバーのポートが、スクリプトの定数・配布するファイルの記載と一致する（正常系）。"""
    # 準備
    text = (PLUGIN_ROOT / file).read_text(encoding="utf-8")
    # 実行
    port = _shipped()["MINDSTELLA_PORT"]
    # 検証
    assert port == MINDSTELLA_DEFAULT_PORT
    assert re.findall(pattern, text) == [str(port)]


def test_shipped_screen_waits() -> None:
    """配る書き出しの画面が定数で持つ待ちの上限が、ファイルの値と一致する（正常系）。"""
    # 準備
    source = (REPO_ROOT / "frontend/src/shared/core/wait-limits.ts").read_text(encoding="utf-8")
    block = source.split("WAIT_LIMIT_DEFAULTS = {")[1].split("}")[0]
    screen = {match[1]: int(match[2]) for match in re.finditer(r"(\w+)_sec: (\d+)", block)}
    # 実行
    waits = config_defaults.load_defaults(DEFAULTS_FILE).waits
    # 検証
    assert screen == {
        "library": waits["preview.library"],
        "file_check": waits["preview.file_check"],
        "post_reveal": waits["preview.post_reveal"],
        "recording": waits["preview.recording"],
    }
