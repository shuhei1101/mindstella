"""home_settings.py（mindstella のホームの設定の読み込み）の単体テスト。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mindstella.shared import home_settings
from mindstella.shared.config_defaults import WAIT_NAMES
from mindstella.shared.home_settings import InvalidSettingsError
from wait_helpers import set_defaults


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param(
            {"XDG_CONFIG_HOME": "/x", "HOME": "/h"},
            Path("/x/mindstella/settings.yaml"),
            id="xdg",
        ),
        pytest.param({"HOME": "/h"}, Path("/h/.config/mindstella/settings.yaml"), id="home"),
    ],
)
def test_home_settings_path(environ: dict[str, str], expected: Path) -> None:
    """XDG_CONFIG_HOME の有無で場所が変わる（正常系）。"""
    # 実行
    result = home_settings.home_settings_path(environ)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({"XDG_CONFIG_HOME": "/x"}, Path("/x/mindstella/allowed-operations.yaml"), id="xdg"),
        pytest.param({"HOME": "/h"}, Path("/h/.config/mindstella/allowed-operations.yaml"), id="home"),
    ],
)
def test_allowlist_path(environ: dict[str, str], expected: Path) -> None:
    """ホームの設定と同じフォルダにする（正常系）。"""
    # 実行・検証
    assert home_settings.allowlist_path(environ) == expected


def _settings_file(folder: Path, content: str | None) -> Path:
    """設定のファイルのパスを返却する。content が None ならファイルを作らない。"""
    path = folder / "settings.yaml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("content", "balancer_url", "release_on_limit", "query_url"),
    [
        pytest.param(None, None, False, "http://127.0.0.1:50001", id="missing"),
        pytest.param("", None, False, "http://127.0.0.1:50001", id="empty"),
        pytest.param(
            "claude_balancer:\n  url: http://127.0.0.1:8780\naccount:\n  release_on_limit: true\n",
            "http://127.0.0.1:8780",
            True,
            "http://127.0.0.1:8780",
            id="nested",
        ),
    ],
)
def test_load_home_settings(
    monkeypatch: pytest.MonkeyPatch,
    content: str | None,
    balancer_url: str | None,
    query_url: str,
    tmp_path: Path,
    *,
    release_on_limit: bool,
) -> None:
    """ファイルの有無とキーで値が決定し、キーが無ければ既定値にする（正常系）。"""
    # 準備
    set_defaults(monkeypatch, release_on_limit=False)
    path = _settings_file(tmp_path, content)
    # 実行
    result = home_settings.load_home_settings(path)
    # 検証
    assert result.balancer_url == balancer_url
    assert result.release_on_limit is release_on_limit
    assert result.query_url() == query_url


def test_load_home_settings_when_unknown_key(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """知らないキーは記録してスキップする（正常系）。"""
    # 準備
    path = tmp_path / "settings.yaml"
    path.write_text(
        'foo: 1\naccount:\n  bar: 2\n"claude_balancer.url": http://x\n', encoding="utf-8"
    )
    # 実行
    result = home_settings.load_home_settings(path)
    # 検証
    assert result == home_settings.HomeSettings(None, release_on_limit=True)
    assert [record.levelname for record in caplog.records] == ["WARNING", "WARNING", "WARNING"]
    assert "foo" in caplog.text
    assert "account.bar" in caplog.text
    assert "claude_balancer.url" in caplog.text


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("claude_balancer: [\n", id="syntax"),
        pytest.param("- 1\n- 2\n", id="list"),
        pytest.param("claude_balancer: 1\n", id="balancer-not-mapping"),
        pytest.param("account:\n  - true\n", id="account-not-mapping"),
        pytest.param("claude_balancer:\n  url: ftp://x\n", id="url"),
        pytest.param('account:\n  release_on_limit: "no"\n', id="release"),
    ],
)
def test_load_home_settings_when_invalid(content: str, tmp_path: Path) -> None:
    """読み込めない・型が違うときは InvalidSettingsError（異常系）。"""
    # 準備
    path = tmp_path / "settings.yaml"
    path.write_text(content, encoding="utf-8")
    # 実行・検証
    with pytest.raises(InvalidSettingsError, match=r"settings\.yaml"):
        home_settings.load_home_settings(path)


@pytest.mark.parametrize(
    ("content", "public_url", "public_host"),
    [
        pytest.param(
            "preview:\n  public_url: https://Preview.example.test/\n",
            "https://Preview.example.test",
            "preview.example.test",
            id="trailing_slash",
        ),
        pytest.param(
            "preview:\n  public_url: http://preview.example.test:8443\n",
            "http://preview.example.test:8443",
            "preview.example.test",
            id="with_port",
        ),
        pytest.param("account:\n  release_on_limit: true\n", None, None, id="missing"),
    ],
)
def test_load_home_settings_public_url(
    content: str, public_url: str | None, public_host: str | None, tmp_path: Path
) -> None:
    """公開 URL の基底を末尾の / を除いて読み込む（正常系）。"""
    # 準備
    path = tmp_path / "settings.yaml"
    path.write_text(content, encoding="utf-8")
    # 実行
    result = home_settings.load_home_settings(path)
    # 検証
    assert (result.public_url, result.public_host()) == (public_url, public_host)


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("preview:\n  public_url: https://x.test/w/\n", id="with_path"),
        pytest.param("preview:\n  public_url: ftp://x.test\n", id="scheme"),
        pytest.param("preview:\n  public_url: 1\n", id="number"),
        pytest.param("preview: 1\n", id="not_mapping"),
    ],
)
def test_load_home_settings_when_public_url_invalid(content: str, tmp_path: Path) -> None:
    """パスを持つ・スキームが違う公開 URL は断る（異常系）。"""
    # 準備
    path = tmp_path / "settings.yaml"
    path.write_text(content, encoding="utf-8")
    # 実行・検証
    with pytest.raises(InvalidSettingsError, match="preview"):
        home_settings.load_home_settings(path)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param("repository:\n  path: ~/repo/mindstella/\n", "~/repo/mindstella", id="trailing_slash"),
        pytest.param("repository:\n  path: /srv/mindstella\n", "/srv/mindstella", id="absolute"),
        pytest.param("", None, id="missing"),
        pytest.param("repository: {}\n", None, id="empty"),
    ],
)
def test_load_home_settings_repository_path(content: str, expected: str | None, tmp_path: Path) -> None:
    """mindstella のリポジトリの作業ツリーのパスを、末尾の / を除いて返却する（正常系）。"""
    # 実行
    result = home_settings.load_home_settings(_settings_file(tmp_path, content))
    # 検証
    assert result.repository_path == expected


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("repository:\n  path: repo/mindstella\n", id="relative"),
        pytest.param("repository:\n  path: /a b\n", id="blank"),
        pytest.param("repository:\n  path: '/a\\b'\n", id="backslash"),
        pytest.param("repository:\n  path: 1\n", id="number"),
        pytest.param("repository: 1\n", id="not_mapping"),
    ],
)
def test_load_home_settings_when_repository_path_invalid(content: str, tmp_path: Path) -> None:
    """取り込みの行に使用できないパスは断る（異常系）。"""
    # 実行・検証
    with pytest.raises(InvalidSettingsError, match="repository"):
        home_settings.load_home_settings(_settings_file(tmp_path, content))


@pytest.mark.parametrize(
    ("content", "name", "expected", "unknown"),
    [
        pytest.param("", "tmux.command", 10.0, [], id="missing"),
        pytest.param("tmux:\n  command:\n    timeout_sec: 20\n", "tmux.command", 20.0, [], id="specified"),
        pytest.param(
            "claude_input:\n  paste:\n    timeout_sec: 20\n    foo: 1\n",
            "claude_input.paste",
            20.0,
            ["claude_input.paste.foo"],
            id="unknown_key",
        ),
    ],
)
def test_load_home_settings_waits(
    content: str,
    name: str,
    expected: float,
    unknown: list[str],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """待ちの上限を入れ子のキーから読み込む（正常系）。"""
    # 実行
    result = home_settings.load_home_settings(_settings_file(tmp_path, content))
    # 検証
    assert result.waits[name] == expected
    assert result.waits.keys() == set(WAIT_NAMES)
    assert [record.getMessage().split(": ")[-1] for record in caplog.records] == unknown


@pytest.mark.parametrize(
    ("content", "key"),
    [
        pytest.param("tmux:\n  command:\n    timeout_sec: 9\n", "tmux.command.timeout_sec", id="too_small"),
        pytest.param("tmux: 1\n", "tmux", id="section_not_mapping"),
        pytest.param("claude_input:\n  stall:\n    timeout_sec: 59\n", "claude_input.stall.timeout_sec", id="nested"),
    ],
)
def test_load_home_settings_when_wait_invalid(content: str, key: str, tmp_path: Path) -> None:
    """待ちの上限の誤りは、ファイルのパスを添えて断る（異常系）。"""
    # 準備
    path = _settings_file(tmp_path, content)
    # 実行・検証
    with pytest.raises(InvalidSettingsError, match=f"{re.escape(str(path))}: {key}"):
        home_settings.load_home_settings(path)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(None, 10.0, id="no_file"),
        pytest.param("unread:\n  lock:\n    timeout_sec: 60\naccount: 1\n", 60.0, id="other_key_invalid"),
    ],
)
def test_load_wait(content: str | None, expected: float, tmp_path: Path) -> None:
    """指定した名前のみを読み込む（正常系）。"""
    # 準備
    path = tmp_path / "missing.yaml" if content is None else _settings_file(tmp_path, content)
    # 実行
    result = home_settings.load_wait(path, "unread.lock")
    # 検証
    assert result["unread.lock"] == expected
