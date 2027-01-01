"""サーバーの結合テストの共通 fixture（ワークスペースと MCP サーバーの起動は tests/workspace_fixtures.py）。"""

from __future__ import annotations

import os
import shutil
import stat
import sys
from typing import TYPE_CHECKING

import pytest

from port_helpers import unaccepted_port

from .allowlist_tool_helpers import AllowlistWorld
from .http_helpers import EventStream
from .permission_dialog_helpers import JudgeMock
from .register_helpers import BASHRC_USER_LINE, RegisterSandbox
from .transcriber_helpers import FakeMode, FakeTranscriber, bind_closed_port, override_sitecustomize

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from session_fixtures import SessionWorld

    from .fixture_types import (
        CallTool,
        FindOldPython,
        LockDirs,
        McpServer,
        StartFakeTranscriber,
        StartMdmarkRefServer,
        StartServer,
        StartVoiceServer,
    )

# 下限より古い Python を探す候補（下限は 3.12）
OLD_PYTHON_NAMES = ("python3.8", "python3.9", "python3.10", "python3.11")

# 読み取りだけにするフォルダの権限
READ_ONLY_MODE = 0o500


@pytest.fixture
def lock_dirs() -> Iterator[LockDirs]:
    """フォルダを読み取りだけにする関数を返却し、テストの後で元に戻す。"""
    # 権限を解除しても書き込めてしまう環境（root・Windows）では、書き込めない場合を作れない
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("書き込みの権限を外せない環境（root か Windows）")
    locked: list[Path] = []

    def _lock(*paths: Path) -> None:
        """引き渡したフォルダを読み取りだけにして、後で戻せるよう記録する。"""
        for path in paths:
            path.chmod(READ_ONLY_MODE)
            locked.append(path)

    yield _lock
    # 一時フォルダを片付けられるよう、権限を戻す
    for path in locked:
        path.chmod(stat.S_IRWXU)


@pytest.fixture
def judge(session_world: SessionWorld) -> Iterator[JudgeMock]:
    """救助エージェントとして起動された偽の Claude Code の結果を決める Mock を返却し、テストの後で待たせているプロセスを終える。"""
    mock = JudgeMock(session_world.record_dir)
    yield mock
    mock.release()


@pytest.fixture
def find_old_python() -> FindOldPython:
    """下限（3.12）より古い Python を探す関数を返却する。無ければ skip する。"""

    def _find() -> str:
        """手元にある 3.8〜3.11 の Python のうち最初のものを返却する。無ければ skip する。"""
        for name in OLD_PYTHON_NAMES:
            found = shutil.which(name)
            if found is not None:
                return found
        pytest.skip("手元に 3.8〜3.11 の Python が無い")

    return _find


@pytest.fixture
def serve_preview(call_tool: CallTool) -> Callable[[Path], str]:
    """ワークスペースの配信を起動して（立っていればそのまま）、URL を返却する関数を返却する。"""

    def _serve(root: Path) -> str:
        """`preview_url` を呼び、配信の URL を返却する。エラーならテストを止める。"""
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"])

    return _serve


@pytest.fixture
def open_events() -> Iterator[Callable[[str], EventStream]]:
    """書き換えの通知につなぐ関数を返却し、テストの後でつないだものを全て閉じる。"""
    opened: list[EventStream] = []

    def _open(base_url: str) -> EventStream:
        """配信の `/api/events` につなぐ。"""
        stream = EventStream(base_url)
        opened.append(stream)
        return stream

    yield _open
    for stream in opened:
        stream.close()


# 文字起こしのサービスの URL を引き渡す環境変数
TRANSCRIBER_URL_ENV = "MINDSTELLA_TRANSCRIBER_URL"


@pytest.fixture
def start_fake_transcriber() -> Iterator[StartFakeTranscriber]:
    """偽の文字起こしのサービスを起動する関数を返却し、テストの後で全て止める。"""
    started: list[FakeTranscriber] = []

    def _start(mode: FakeMode) -> FakeTranscriber:
        """振る舞いの種類で偽のサーバーを空きポートに起動する。"""
        fake = FakeTranscriber(mode=mode)
        fake.start()
        started.append(fake)
        return fake

    yield _start
    for fake in started:
        fake.stop()


@pytest.fixture
def start_voice_server(start_server: StartServer, tmp_path: Path) -> StartVoiceServer:
    """文字起こしのサービスの URL を環境変数に入れて常駐サーバーを起動する関数を返却する。"""

    def _start(transcriber_url: str, overrides: dict[str, dict[str, object]] | None = None) -> McpServer:
        """overrides（モジュール名 → 定数名 → 値）があれば、読み込んだ後に差し替える sitecustomize を通して起動する。"""
        extra_env = {TRANSCRIBER_URL_ENV: transcriber_url}
        # 上限を差し替える: sitecustomize を配置したフォルダを PYTHONPATH に入れる
        if overrides:
            hook_dir = tmp_path / "transcriber-overrides"
            hook_dir.mkdir(exist_ok=True)
            (hook_dir / "sitecustomize.py").write_text(override_sitecustomize(overrides), encoding="utf-8")
            extra_env["PYTHONPATH"] = os.pathsep.join(
                path for path in (str(hook_dir), os.environ.get("PYTHONPATH", "")) if path
            )
        return start_server(extra_env=extra_env)

    return _start

@pytest.fixture
def start_mdmark_ref_server(start_server: StartServer, tmp_path: Path) -> StartMdmarkRefServer:
    """mdmark の ref の解決が問い合わせる npm registry と jsDelivr の基点を差し替えて常駐サーバーを起動する関数を返却する。"""

    def _start(
        npm_registry_url: str, jsdelivr_url: str, extra_overrides: dict[str, dict[str, object]] | None = None
    ) -> McpServer:
        """2 つの基点の URL と、extra_overrides の定数を、読み込んだ後に差し替える sitecustomize を通して起動する。"""
        hook_dir = tmp_path / "mdmark-ref-overrides"
        hook_dir.mkdir(exist_ok=True)
        overrides: dict[str, dict[str, object]] = {
            "mindstella.integrations.mdmark.mdmark_ref": {
                "NPM_REGISTRY_BASE_URL": npm_registry_url,
                "JSDELIVR_BASE_URL": jsdelivr_url,
            },
            **(extra_overrides or {}),
        }
        (hook_dir / "sitecustomize.py").write_text(override_sitecustomize(overrides), encoding="utf-8")
        return start_server(
            extra_env={
                "PYTHONPATH": os.pathsep.join(
                    path for path in (str(hook_dir), os.environ.get("PYTHONPATH", "")) if path
                ),
                # 偽のサーバーへ、環境のプロキシを通さずに届かせる
                "no_proxy": "127.0.0.1",
                "NO_PROXY": "127.0.0.1",
            }
        )

    return _start


@pytest.fixture
def unreachable_transcriber_url() -> Iterator[str]:
    """誰も待ち受けない文字起こしのサービスの URL を返却し、テストの間はそのポートを押さえておく。"""
    held = bind_closed_port()
    yield f"http://127.0.0.1:{held.getsockname()[1]}"
    held.close()


@pytest.fixture
def unaccepted_transcriber_url() -> Iterator[str]:
    """接続を拒否も受理もしない文字起こしのサービスの URL を返却する。"""
    with unaccepted_port() as port:
        yield f"http://127.0.0.1:{port}"


@pytest.fixture
def register_sandbox(tmp_path: Path) -> RegisterSandbox:
    """空のホームのフォルダ（`~/.bashrc` に利用者の行を 1 行持つ）と、偽の `claude`・起動スクリプトを配置する場所を作る。"""
    home = tmp_path / "home"
    tools_dir = tmp_path / "tools"
    records_dir = tmp_path / "records"
    for folder in (home, tools_dir, records_dir):
        folder.mkdir()
    (home / ".bashrc").write_text(f"{BASHRC_USER_LINE}\n", encoding="utf-8")
    return RegisterSandbox(
        root=tmp_path, home=home, tools_dir=tools_dir, records_dir=records_dir
    )


@pytest.fixture
def allowlist(tmp_path: Path) -> AllowlistWorld:
    """start_server が起動する常駐サーバーの、許可の一覧と変更の記録を返却する。"""
    return AllowlistWorld(config_home=tmp_path / "config-home", state_home=tmp_path / "state")
