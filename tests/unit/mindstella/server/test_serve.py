"""serve.py（プレビューの配信の台帳・待ち受け・応答・書き換えの通知・コメントの受け付け）の単体テスト。"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Literal, cast, override
from urllib.parse import urlparse

import httpx
import pytest
import uvicorn
import yaml
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.routing import Route
from starlette.testclient import TestClient

from fakes import fake_like, ignoring_args
from json_values import as_dict, as_dicts, as_list, as_str
from mindstella.features import external_docs
from mindstella.features.change_detection.build_gate import BuildGate
from mindstella.features.external_docs import ExternalRef, ExternalResult
from mindstella.features.preview import preview_hooks
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.integrations.mdmark import mdmark_ref
from mindstella.integrations.transcription.transcriber import (
    TranscriberStoppedError,
    TranscriberUnsupportedError,
    TranscriptionFailedError,
    TranscriptionTimeoutError,
)
from mindstella.server import serve
from mindstella.shared import errors, files_serve, state, store, wait_limits
from mindstella.shared.errors import (
    CommentConflictError,
    CommentInvalidError,
    CommentNotFoundError,
    ItemNotFoundError,
    MindmapError,
    SchemaMismatchError,
    WorkspaceNotFoundError,
    WriteFailedError,
)
from mindstella.shared.workspace_id import workspace_id_of
from record_helpers import ai_update
from wait_helpers import set_waits
from workspace_fixtures import RECORD_DIR, write_yaml

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable, Generator, Iterator
    from pathlib import Path

    from fixture_types import (
        MakeComment,
        MakeEdit,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        WriteComments,
        WriteEdits,
        WriteThreads,
    )

# 配信のテストで使用する待ち受けのポート（check_host・check_origin の比較用。実際には待ち受けない）
PORT = 5000

# 接続や応答を待つ上限秒数
HTTP_TIMEOUT_SEC = 60

# 重ねた呼び出しが待ち始めるまで置く秒数
OVERLAP_WAIT_SEC = 0.2

# 書き換えの通知の比較の起点の読み込みを遅らせる秒数
BASELINE_DELAY_SEC = 0.3

# 前のバージョンの前回開いた日時のファイルに入れていた日時
FIRST_OPENED = "2026-10-04T13:05:00+00:00"

# 旧更新日時（書き換えたかを更新日時で確認するため、先にファイルをこの時刻へ戻す）
OLD_MTIME_SEC = 1_000_000_000


# 経路を登録するメソッド（常駐サーバーの server.py と同じ）
PREVIEW_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]


@pytest.fixture
def registry() -> Iterator[serve.PreviewRegistry]:
    """常駐サーバーのポートを PORT にした配信の台帳を作り、使用し終わったら全てのワークスペースを配るのをやめる。"""
    created = serve.PreviewRegistry(threading.Lock(), port=PORT)
    yield created
    created.stop_all()


@pytest.fixture
def make_registry() -> Iterator[Callable[[serve.ExternalAccess], serve.PreviewRegistry]]:
    """外から閲覧する設定つきの配信の台帳を作る関数を返却し、使用し終わったら作った台帳の配信を全て止める。"""
    created: list[serve.PreviewRegistry] = []

    def _make(external: serve.ExternalAccess) -> serve.PreviewRegistry:
        """external を引き渡した台帳を作って記録する。"""
        registry = serve.PreviewRegistry(threading.Lock(), port=PORT, external=external)
        created.append(registry)
        return registry

    yield _make
    for registry in created:
        registry.stop_all()


def _preview_app(registry: serve.PreviewRegistry) -> Starlette:
    """常駐サーバーと同じく、/w/{workspace} と /w/{workspace}/{rest} を PreviewEndpoint に登録したアプリを作る。"""
    endpoint = serve.PreviewEndpoint(registry)
    return Starlette(
        routes=[
            Route(f"{serve.PREVIEW_PREFIX}/{{workspace}}", endpoint.__call__, methods=PREVIEW_METHODS),
            Route(
                f"{serve.PREVIEW_PREFIX}/{{workspace}}/{{rest:path}}",
                endpoint.__call__,
                methods=PREVIEW_METHODS,
            ),
        ]
    )


def _client(registry: serve.PreviewRegistry) -> TestClient:
    """経路を登録したアプリを、Host が 127.0.0.1:{PORT} になる TestClient で呼べるようにする。"""
    return TestClient(_preview_app(registry), base_url=f"http://127.0.0.1:{PORT}")


def _path_of(url: str) -> str:
    """画面の URL からパスだけを取り出す。"""
    return urlparse(url).path


def _base_of(url: str) -> str:
    """画面の URL から、ワークスペースのパスの頭（/w/{workspace}）を取り出す。"""
    return _path_of(url).removesuffix(serve.PAGE_PATH)


class _FinishedProcess:
    """終了済みのフックの子プロセスの代わり（終了コードを指定しなければ 0）。"""

    def __init__(self, returncode: int = 0) -> None:
        """終了コードを受け取る。"""
        self.returncode = returncode

    def wait(self, timeout: float | None = None) -> int:
        """終了済みなので、すぐ終了コードを返却する。"""
        return self.returncode

    def poll(self) -> int:
        """終了済みの終了コードを返却する。"""
        return self.returncode


def _record_hook_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[str, ...], int, str, str]]:
    """preview_hooks.run_hook を、呼ばれた引数を記録して終了済みの子プロセスを返却する関数に差し替え、記録する入れ物を返却する。"""
    calls: list[tuple[tuple[str, ...], int, str, str]] = []

    def _run_hook(command: tuple[str, ...], port: int, name: str, path: str) -> _FinishedProcess:
        """フックを起動せずに、指定された引数だけを記録する。"""
        calls.append((command, port, name, path))
        return _FinishedProcess()

    monkeypatch.setattr(preview_hooks, "run_hook", _run_hook)
    return calls


def _page_path_of(root: Path) -> str:
    """ワークスペースの画面のパス（/w/{ID}/）を返却する。"""
    return serve.page_path(workspace_id_of(root))


def _context(root: Path, settings: dict[str, object] | None = None) -> serve.ServeContext:
    """ワークスペースを配る文脈（待ち受けず、ポートだけ持つ）を作る。最後に検査に通った設定は settings（無ければ空）。"""
    return serve.ServeContext(
        root=root,
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder(store.as_settings({} if settings is None else settings)),
    )


def test_start(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """同じワークスペースは同じ URL、別なら別の URL。どれも常駐サーバーのポートの /w/{ID} の下（正常系）。"""
    # 準備
    first = make_workspace(make_item("D-1"), name="first")
    second = make_workspace(make_item("D-1"), name="second")
    # 実行
    url1, started1 = registry.start(first)
    again_url1, started_again = registry.start(first)
    url2, started2 = registry.start(second)
    # 検証
    assert (started1, started_again, started2) == (True, False, True)
    assert again_url1 == url1
    assert url1 == f"http://127.0.0.1:{PORT}{_page_path_of(first)}"
    assert url2 == f"http://127.0.0.1:{PORT}{_page_path_of(second)}"
    assert url1 != url2


def test_url_of(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配っているワークスペースだけ URL を返却する（正常系）。"""
    # 準備
    first = make_workspace(make_item("D-1"), name="first")
    second = make_workspace(make_item("D-1"), name="second")
    url, _started = registry.start(first)
    # 実行
    first_url = registry.url_of(first)
    second_url = registry.url_of(second)
    # 検証
    assert first_url == url
    assert second_url is None
    # url_of は配り始めないので、台帳は 1 つのまま
    assert len(registry._servers) == 1


def _start_named(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    names: list[str],
) -> dict[str, dict[str, object]]:
    """名前のワークスペースを並びの順に作って start し、名前 → 一覧に出るはずの要素を返却する。"""
    started: dict[str, dict[str, object]] = {}
    for name in names:
        root = make_workspace(make_item("D-1"), name=name)
        url, _started = registry.start(root)
        started[name] = {"workspace": str(root.resolve()), "url": url}
    return started


@pytest.mark.parametrize(
    ("started_names", "expected_names"),
    [
        pytest.param(["b", "a"], ["a", "b"], id="two_previews"),
        pytest.param([], [], id="no_previews"),
    ],
)
def test_listing(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    started_names: list[str],
    expected_names: list[str],
) -> None:
    """ワークスペースの昇順に、画面の URL と並べる（正常系）。"""
    # 準備
    started = _start_named(registry, make_workspace, make_item, started_names)
    expected = [started[name] for name in expected_names]
    # 実行
    result = registry.listing()
    # 検証
    assert result == expected


def _start_expecting_mismatch(registry: serve.PreviewRegistry, root: Path) -> list[str]:
    """start が SchemaMismatchError を送出することを確認し、その lines を返却する。"""
    with pytest.raises(SchemaMismatchError) as raised:
        registry.start(root)
    return raised.value.lines


def test_start_when_settings_invalid(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, valid_settings: dict[str, object]
) -> None:
    """config.yaml が合わなければ配らず、修正すれば配る（異常系）。"""
    # 準備
    root = make_workspace(settings={**valid_settings, "display": {"visible_kinds": ["rainbow"]}})
    # 実行（合わない間は 2 回とも配らず、修正した後の 1 回で配る）
    first_lines = _start_expecting_mismatch(registry, root)
    second_lines = _start_expecting_mismatch(registry, root)
    servers_while_invalid = dict(registry._servers)
    write_yaml(
        root / RECORD_DIR / "config.yaml",
        {**valid_settings, "display": {"visible_kinds": ["decisions"]}},
    )
    url, started = registry.start(root)
    # 検証
    assert first_lines[0].startswith("config.yaml: display.visible_kinds")
    assert second_lines[0].startswith("config.yaml: display.visible_kinds")
    assert servers_while_invalid == {}
    assert started is True
    assert url.endswith("/")


def test_start_when_start_hook_set(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配り始めたときだけ、常駐サーバーのポート・名前・画面のパスで起動時のフックを呼ぶ（正常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    registry = make_registry(serve.ExternalAccess(start_hook=("hook",)))
    root = make_workspace(make_item("D-1"), name="家計簿")
    # 実行（2 回目は配っているので呼ばれない）
    registry.start(root)
    registry.start(root)
    # 検証
    assert calls == [(("hook",), PORT, "家計簿", _page_path_of(root))]


def test_start_when_id_conflicts(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ID が配っている別のフォルダと同じなら WorkspaceIdConflictError で配らず、フックも呼ばない（異常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    registry = make_registry(serve.ExternalAccess(start_hook=("hook",)))
    first = make_workspace(make_item("D-1"), name="first")
    config_path = first / RECORD_DIR / "config.yaml"
    write_yaml(config_path, {**as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8")))), "id": "mindstella-first-3f2a9c"})
    registry.start(first)
    copied = tmp_path / "copied"
    shutil.copytree(first, copied)
    workspace_id = workspace_id_of(first)
    # 実行・検証
    with pytest.raises(errors.WorkspaceIdConflictError) as raised:
        registry.start(copied)
    assert workspace_id in str(raised.value)
    assert str(first.resolve()) in str(raised.value)
    assert list(registry._servers) == [first.resolve()]
    assert calls == [(("hook",), PORT, "first", _page_path_of(first))]


def _hooks_of(registry: serve.PreviewRegistry) -> preview_hooks.PreviewHooks:
    """台帳が持つ外の入口の登録の管理を返却する。"""
    return registry._hooks


def _wait_hook_lock(registry: serve.PreviewRegistry, root: Path) -> None:
    """配り始めたときの起動時のフックの終わり（確認とフックの鍵が放されること）を待つ。"""
    hooks = _hooks_of(registry)
    workspace_id = workspace_id_of(root)
    hooks.acquire(workspace_id, wait_sec=HTTP_TIMEOUT_SEC)
    hooks.release(workspace_id)


def test_start_when_hook_lock_held(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """確認とフックの鍵を取れなければ配らず、待つ間もほかのワークスペースの URL を返却する（異常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    monkeypatch.setattr(wait_limits, "registration_wait_sec", lambda: 0.5)
    registry = make_registry(serve.ExternalAccess(start_hook=("hook",)))
    other = make_workspace(make_item("D-1"), name="other")
    root = make_workspace(make_item("D-1"), name="first")
    registry.start(other)
    _hooks_of(registry).acquire(workspace_id_of(root))
    failures: list[errors.ApiError] = []

    def _start() -> None:
        """鍵を取れない start のエラーを記録する。"""
        with pytest.raises(errors.ApiError, match="前のフックが終わっていません") as raised:
            registry.start(root)
        failures.append(raised.value)

    waiting = threading.Thread(target=_start)
    # 実行
    waiting.start()
    started_at = time.monotonic()
    other_url = registry.url_of(other)
    elapsed = time.monotonic() - started_at
    waiting.join(timeout=HTTP_TIMEOUT_SEC)
    url_while_held = registry.url_of(root)
    _hooks_of(registry).release(workspace_id_of(root))
    _url, started = registry.start(root)
    # 検証
    assert [(error.status, error.stage) for error in failures] == [(503, "registration")]
    assert other_url is not None
    assert elapsed < 0.3
    assert url_while_held is None
    assert started is True
    assert [call[2] for call in calls] == ["other", "first"]


def test_start_when_failed_releases_hook_lock(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配れなかったときは確認とフックの鍵を放す（異常系）。"""
    # 準備
    _record_hook_calls(monkeypatch)
    monkeypatch.setattr(wait_limits, "registration_wait_sec", lambda: 0.1)
    registry = make_registry(serve.ExternalAccess(start_hook=("hook",)))
    root = make_workspace(settings={**valid_settings, "display": {"visible_kinds": ["rainbow"]}})
    # 実行
    _start_expecting_mismatch(registry, root)
    write_yaml(
        root / RECORD_DIR / "config.yaml",
        {**valid_settings, "display": {"visible_kinds": ["decisions"]}},
    )
    _url, started = registry.start(root)
    # 検証
    assert started is True


def test_url_of_id(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配っている ID だけ URL を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)
    # 実行
    found = registry.url_of_id(workspace_id_of(root))
    missing = registry.url_of_id("mindstella-x-000000")
    # 検証
    assert found == url
    assert missing is None


def test_ensure_registered(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配っているワークスペースの登録が無ければ、同じ引数で起動時のフックを呼び直す（正常系）。"""
    # 準備
    calls: list[tuple[tuple[str, ...], int, str, str]] = []
    codes = {"start": 0, "check": 3}

    def _run_hook(command: tuple[str, ...], port: int, name: str, path: str) -> _FinishedProcess:
        """引数を記録し、コマンドごとに決めた終了コードで終了済みの子プロセスを返却する。"""
        calls.append((command, port, name, path))
        return _FinishedProcess(codes[command[0]])

    monkeypatch.setattr(preview_hooks, "run_hook", _run_hook)
    registry = make_registry(serve.ExternalAccess(start_hook=("start",), check_hook=("check",)))
    root = make_workspace(make_item("D-1"), name="家計簿")
    registry.start(root)
    _wait_hook_lock(registry, root)
    # 実行
    result = registry.ensure_registered(workspace_id_of(root))
    # 検証
    assert result == "registered"
    assert calls == [
        (("start",), PORT, "家計簿", _page_path_of(root)),
        (("check",), PORT, "家計簿", _page_path_of(root)),
        (("start",), PORT, "家計簿", _page_path_of(root)),
    ]


def test_ensure_registered_when_hooks_skipped(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """隔てた起動では確認しない（正常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    registry = make_registry(
        serve.ExternalAccess(start_hook=("start",), check_hook=("check",), skip_hooks=True)
    )
    root = make_workspace(make_item("D-1"))
    registry.start(root)
    # 実行
    result = registry.ensure_registered(workspace_id_of(root))
    # 検証
    assert result == "unchecked"
    assert calls == []


@pytest.mark.parametrize(
    ("external", "watched"),
    [
        pytest.param(serve.ExternalAccess(start_hook=("s",), check_hook=("c",)), 1, id="both"),
        pytest.param(serve.ExternalAccess(start_hook=("s",)), 0, id="no_check_hook"),
        pytest.param(serve.ExternalAccess(check_hook=("c",)), 0, id="no_start_hook"),
        pytest.param(
            serve.ExternalAccess(start_hook=("s",), check_hook=("c",), skip_hooks=True), 0, id="isolated"
        ),
    ],
)
def test_start_registration_watch(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    external: serve.ExternalAccess,
    watched: int,
) -> None:
    """両方のフックがあり隔てた起動でないときだけ見回りを始める（正常系）。"""
    # 準備
    _record_hook_calls(monkeypatch)
    registry = make_registry(external)
    root = make_workspace(make_item("D-1"))
    registry.start(root)
    received: list[list[str]] = []

    def _start_watch(
        served_ids: Callable[[], list[str]], ensure: Callable[[str], object], stop: threading.Event
    ) -> threading.Thread:
        """見回らずに、配っているワークスペースの ID を記録する。"""
        received.append(served_ids())
        return threading.Thread()

    monkeypatch.setattr(preview_hooks, "start_registration_watch", _start_watch)
    # 実行
    thread = registry.start_registration_watch(threading.Event())
    # 検証
    assert received == [[workspace_id_of(root)]] * watched
    assert (thread is not None) is bool(watched)


def test_context_of(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配っている ID はその文脈、配っていない ID は None（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    registry.start(root)
    # 実行
    found = registry.context_of(workspace_id_of(root))
    missing = registry.context_of("mindstella-x-000000")
    # 検証
    assert found is not None
    assert found.root == root.resolve()
    assert missing is None


def test_resume(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配信の再開の関数で配り始めたワークスペースの文脈を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace_id = workspace_id_of(root)
    called: list[str] = []

    def _resumer(requested: str) -> bool:
        called.append(requested)
        registry.start(root)
        return True

    registry.set_resumer(_resumer)
    # 実行
    found = registry.resume(workspace_id)
    # 検証
    assert found is not None
    assert found.root == root.resolve()
    assert called == [workspace_id]


def _set_not_resumable(registry: serve.PreviewRegistry) -> None:
    """偽を返却する配信の再開の関数を渡す。"""
    registry.set_resumer(lambda _requested: False)


def _set_nothing(_registry: serve.PreviewRegistry) -> None:
    """配信の再開の関数を渡さない。"""


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_set_not_resumable, id="not_resumable"),
        pytest.param(_set_nothing, id="without_resumer"),
    ],
)
def test_resume_not_resumable(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    prepare: Callable[[serve.PreviewRegistry], None],
) -> None:
    """再開できない・関数を持たない場合は None を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    prepare(registry)
    # 実行
    found = registry.resume(workspace_id_of(root))
    # 検証
    assert found is None


def test_stop_all(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """やめた後はどのワークスペースも引けない（正常系）。"""
    # 準備
    first = make_workspace(make_item("D-1"), name="first")
    second = make_workspace(make_item("D-1"), name="second")
    registry.start(first)
    registry.start(second)
    # 実行
    registry.stop_all()
    # 検証
    assert registry.url_of(first) is None
    assert registry.url_of(second) is None
    assert registry.context_of(workspace_id_of(first)) is None
    assert registry.listing() == []


class FakeDetector:
    """変更の検知の代わりに、始めたことと止めたことを記録する。"""

    def __init__(self, root: Path, *_args: object, **_kwargs: object) -> None:
        """ワークスペースのフォルダを持つ。"""
        self.root = root
        self.stopped = False

    def start(self) -> None:
        """何もしない。"""

    def stop(self) -> None:
        """止めたことを記録する。"""
        self.stopped = True


@pytest.fixture
def detected_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[serve.PreviewRegistry]:
    """変更の検知を偽物にした、状態のフォルダつきの配信の台帳。"""
    monkeypatch.setattr(serve, "ChangeDetector", FakeDetector)
    created = serve.PreviewRegistry(threading.Lock(), port=PORT, state_root=tmp_path / "state")
    yield created
    created.stop_all()


def test_stop_workspace(
    detected_registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """一致するワークスペースと変更の検知だけやめる（正常系）。"""
    # 準備
    first = make_workspace(make_item("D-1"), name="a")
    second = make_workspace(make_item("D-1"), name="b")
    detected_registry.start(first)
    detected_registry.start(second)
    detector = detected_registry._detectors[first.resolve()]
    assert isinstance(detector, FakeDetector)
    first_id = workspace_id_of(first)
    # 実行
    detected_registry.stop_workspace(first_id)
    # 検証
    assert detected_registry.url_of(first) is None
    assert detected_registry.context_of(first_id) is None
    assert detector.stopped is True
    assert detected_registry.url_of(second) is not None
    assert second.resolve() in detected_registry._detectors


def test_start_when_folder_moved(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配っているフォルダを移した先を配ると、前のフォルダの配信をやめて移した先を同じ URL で配る（正常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    monkeypatch.setattr(serve, "ChangeDetector", FakeDetector)
    registry = serve.PreviewRegistry(
        threading.Lock(),
        port=PORT,
        external=serve.ExternalAccess(start_hook=("start",), stop_hook=("stop",)),
        state_root=tmp_path / "state",
    )
    first = make_workspace(make_item("D-1"), name="first")
    config_path = first / RECORD_DIR / "config.yaml"
    write_yaml(config_path, {**as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8")))), "id": "mindstella-first-3f2a9c"})
    first_url, _started = registry.start(first)
    detector = registry._detectors[first.resolve()]
    assert isinstance(detector, FakeDetector)
    moved = tmp_path / "moved"
    first.rename(moved)
    page = _page_path_of(moved)
    try:
        # 実行
        result = registry.start(moved)
        # 検証
        assert result == (first_url, True)
        context = registry.context_of("mindstella-first-3f2a9c")
        assert context is not None
        assert context.root == moved.resolve()
        assert detector.stopped is True
        assert calls == [
            (("start",), PORT, "first", page),
            (("stop",), PORT, "first", page),
            (("start",), PORT, "moved", page),
        ]
    finally:
        registry.stop_all()


def _stop_one(registry: serve.PreviewRegistry, root: Path) -> None:
    """そのワークスペースを配るのをやめる。"""
    registry.stop_workspace(workspace_id_of(root))


def _stop_every(registry: serve.PreviewRegistry, _root: Path) -> None:
    """全てのワークスペースを配るのをやめる。"""
    registry.stop_all()


def _start_moved(registry: serve.PreviewRegistry, root: Path) -> None:
    """フォルダを改名して移した先を配る。"""
    moved = root.parent / "moved"
    root.rename(moved)
    registry.start(moved)


@pytest.mark.parametrize(
    ("stop", "expected_held"),
    [
        pytest.param(_stop_one, ["first"], id="stop_workspace"),
        pytest.param(_stop_every, ["first"], id="stop_all"),
        pytest.param(_start_moved, ["first", "moved"], id="moved"),
    ],
)
def test_stop_workspace_releases_results(
    detected_registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    stop: Callable[[serve.PreviewRegistry, Path], None],
    expected_held: list[str],
) -> None:
    """配る間のみ、読み込みの結果を保持する（正常系）。"""
    # 準備
    held: list[str] = []
    released: list[str] = []
    monkeypatch.setattr(serve, "hold_workspace", fake_like(serve.hold_workspace)(lambda root: held.append(root.name)))
    monkeypatch.setattr(serve, "release_workspace", fake_like(serve.release_workspace)(lambda root: released.append(root.name)))
    root = make_workspace(settings={**valid_settings, "id": "mindstella-first-3f2a9c"}, name="first")
    detected_registry.start(root)
    # 実行
    stop(detected_registry, root)
    # 検証
    assert held == expected_held
    assert released == ["first"]


def test_stop_workspace_when_not_served(
    detected_registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配っていない ID なら何も変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url, _started = detected_registry.start(root)
    # 実行
    detected_registry.stop_workspace("mindstella-x-000000")
    # 検証
    assert detected_registry.url_of(root) == url


def test_stop_workspace_then_start(
    detected_registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """やめた後の start で配信と変更の検知を新規に始める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detected_registry.start(root)
    detected_registry.stop_workspace(workspace_id_of(root))
    # 実行
    _url, started = detected_registry.start(root)
    # 検証
    assert started is True
    assert root.resolve() in detected_registry._detectors


def test_stop_workspace_when_stop_hook_set(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """やめたワークスペースについて 1 回だけ終了時のフックを呼ぶ（正常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    registry = make_registry(serve.ExternalAccess(stop_hook=("hook",)))
    root = make_workspace(make_item("D-1"), name="家計簿")
    registry.start(root)
    # 実行
    registry.stop_workspace(workspace_id_of(root))
    # 検証
    assert calls == [(("hook",), PORT, "家計簿", _page_path_of(root))]


def test_stop_all_when_stop_hook_set(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配っているワークスペースごとに 1 回だけ終了時のフックを呼ぶ（正常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    registry = make_registry(serve.ExternalAccess(stop_hook=("hook",)))
    first = make_workspace(make_item("D-1"), name="first")
    second = make_workspace(make_item("D-1"), name="second")
    registry.start(first)
    registry.start(second)
    # 実行（2 回目は台帳が空なので何もしない）
    registry.stop_all()
    registry.stop_all()
    # 検証
    assert sorted(calls, key=lambda call: call[2]) == [
        (("hook",), PORT, "first", _page_path_of(first)),
        (("hook",), PORT, "second", _page_path_of(second)),
    ]


def test_stop_all_when_stop_hook_fails(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """終了時のフックが失敗すると、失敗を通知してから戻る（正常系）。"""
    # 準備
    notified: list[tuple[str, str, str]] = []

    def _notify(
        name: str, kind: str, reason: str, detail: str, url: str | None
    ) -> threading.Thread:
        """送信せずに種類・理由・詳細を記録し、終了済みのスレッドを返却する。"""
        notified.append((kind, reason, detail))
        done = threading.Thread(target=lambda: None)
        done.start()
        done.join()
        return done

    monkeypatch.setattr(preview_hooks.notify, "notify_hook_failed", _notify)
    registry = make_registry(serve.ExternalAccess(stop_hook=_python_hook("raise SystemExit(2)")))
    registry.start(make_workspace(make_item("D-1"), name="first"))
    registry.start(make_workspace(make_item("D-1"), name="second"))
    # 実行
    registry.stop_all()
    # 検証
    assert notified == [("stop", "exit_code", "2"), ("stop", "exit_code", "2")]


def test_stop_all_when_reentered(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """やめている途中に同じスレッドから呼ばれても止まらず、フックを重ねて呼ばない（正常系）。"""
    # 準備（鍵が戻らない実装でも後片付けで止まらないよう、後片付けの fixture を使用せずテスト自身で止める）
    registry = serve.PreviewRegistry(
        threading.Lock(), port=PORT, external=serve.ExternalAccess(stop_hook=("hook",))
    )
    root = make_workspace(make_item("D-1"))
    registry.start(root)
    calls: list[tuple[tuple[str, ...], int, str, str]] = []

    def _run_hook(command: tuple[str, ...], port: int, name: str, path: str) -> _FinishedProcess:
        """引数を記録し、フックの中から同じ台帳の stop_all を呼び直す。"""
        calls.append((command, port, name, path))
        registry.stop_all()
        return _FinishedProcess()

    monkeypatch.setattr(preview_hooks, "run_hook", _run_hook)
    # 実行（鍵を持ったまま呼び直すと戻らないので、戻らないことを失敗にできるよう別スレッドで呼ぶ）
    runner = threading.Thread(target=registry.stop_all, daemon=True)
    runner.start()
    runner.join(timeout=HTTP_TIMEOUT_SEC)
    # 検証
    assert not runner.is_alive()
    assert len(calls) == 1
    assert registry.url_of(root) is None


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        pytest.param("127.0.0.1:5000", True, id="loopback"),
        pytest.param("LOCALHOST:5000", True, id="localhost_uppercase"),
        pytest.param("127.0.0.1:5001", False, id="other_port"),
        pytest.param("attacker.example:5000", False, id="other_name"),
        pytest.param(None, False, id="missing"),
    ],
)
def test_check_host(host: str | None, *, expected: bool) -> None:
    """端末の中の名前と同じポートだけ通す（正常系）。"""
    # 実行
    result = serve.check_host(host, PORT, allowed_hosts=frozenset())
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        pytest.param("preview.example.test", True, id="allowed"),
        pytest.param("PREVIEW.example.test:8443", True, id="allowed_uppercase_with_port"),
        pytest.param("other.example.test", False, id="other_name"),
        pytest.param("preview.example.test.attacker.example", False, id="longer_name"),
    ],
)
def test_check_host_when_allowed(host: str, *, expected: bool) -> None:
    """許可したホスト名はポートを問わず通す（正常系）。"""
    # 実行
    result = serve.check_host(host, PORT, allowed_hosts=frozenset({"preview.example.test"}))
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        pytest.param(None, True, id="missing"),
        pytest.param("http://127.0.0.1:5000", True, id="loopback"),
        pytest.param("http://localhost:5000", True, id="localhost"),
        pytest.param("https://attacker.example", False, id="other_site"),
        pytest.param("http://127.0.0.1:5001", False, id="other_port"),
    ],
)
def test_check_origin(origin: str | None, *, expected: bool) -> None:
    """無いか配信と同じ送信元だけ通す（正常系）。"""
    # 実行
    result = serve.check_origin(origin, PORT, allowed_hosts=frozenset())
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        pytest.param("https://preview.example.test", True, id="https"),
        pytest.param("http://preview.example.test:8443", True, id="http_with_port"),
        pytest.param("ftp://preview.example.test", False, id="other_scheme"),
        pytest.param("https://other.example.test", False, id="other_name"),
    ],
)
def test_check_origin_when_allowed(origin: str, *, expected: bool) -> None:
    """許可したホスト名の https / http の送信元を通す（正常系）。"""
    # 実行
    result = serve.check_origin(origin, PORT, allowed_hosts=frozenset({"preview.example.test"}))
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("Preview.Example.test:8443", "preview.example.test", id="port_removed"),
        pytest.param("preview.example.test", "preview.example.test", id="no_port"),
        pytest.param("preview.example.test:", "preview.example.test:", id="empty_port_kept"),
    ],
)
def test_host_part(value: str, expected: str) -> None:
    """末尾のポートだけを除外して小文字にする（正常系）。"""
    # 実行
    result = serve.host_part(value)
    # 検証
    assert result == expected


def test_load_external_access() -> None:
    """4 つの環境変数を読み分ける（正常系）。"""
    # 準備
    environ = {
        "MINDSTELLA_ALLOWED_HOSTS": " Preview.example.test , ,https://x.example,a.example:443 ",
        "MINDSTELLA_PREVIEW_START_HOOK": "pub add",
        "MINDSTELLA_PREVIEW_STOP_HOOK": "pub rm",
        "MINDSTELLA_PREVIEW_CHECK_HOOK": "pub check",
    }
    # 実行
    result = serve.load_external_access(environ)
    # 検証（空の要素と、`:`・`/` を含む要素は捨てる）
    assert result.allowed_hosts == frozenset({"preview.example.test"})
    assert result.start_hook == ("pub", "add")
    assert result.stop_hook == ("pub", "rm")
    assert result.check_hook == ("pub", "check")


def test_load_external_access_when_empty() -> None:
    """どれも無ければ空の既定値（正常系）。"""
    # 実行
    result = serve.load_external_access({})
    # 検証
    assert result == serve.ExternalAccess()


def test_load_external_access_when_hook_unparsable() -> None:
    """分けられないフックは空にする（異常系）。"""
    # 実行（閉じない引用符は例外を送出せず、空にする）
    result = serve.load_external_access({"MINDSTELLA_PREVIEW_START_HOOK": 'pub "add'})
    # 検証
    assert result.start_hook == ()


def _python_hook(code: str) -> tuple[str, ...]:
    """code を実行する Python のコマンド（末尾の引数は読み捨てる）。"""
    return (sys.executable, "-c", code)


@pytest.mark.parametrize(
    ("workspace_id", "expected"),
    [
        pytest.param("mindstella-notes-3f2a9c", "/w/mindstella-notes-3f2a9c/", id="ascii"),
        pytest.param(
            "mindstella-家計簿-3f2a9c",
            "/w/mindstella-%E5%AE%B6%E8%A8%88%E7%B0%BF-3f2a9c/",
            id="japanese",
        ),
    ],
)
def test_page_path(workspace_id: str, expected: str) -> None:
    """日本語を含む ID をパーセントエンコードする（正常系）。"""
    # 実行
    result = serve.page_path(workspace_id)
    # 検証
    assert result == expected


def test_problem_response() -> None:
    """問題の JSON を作る（正常系）。"""
    # 実行
    response = serve.problem_response(404, "項目がありません: D-99")
    # 検証
    assert response.content_type == "application/problem+json; charset=utf-8"
    assert cast("object", json.loads(response.body)) == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "項目がありません: D-99",
    }


def _write_spa_dir(spa_dir: Path) -> None:
    """SPA の出力のフォルダに index.html と assets/app.js を配置する。"""
    (spa_dir / "assets").mkdir(parents=True)
    (spa_dir / "index.html").write_text('<div id="root"></div>', encoding="utf-8")
    (spa_dir / "assets" / "app.js").write_text("console.log('app');", encoding="utf-8")


def test_spa_response(tmp_path: Path) -> None:
    """index.html と出力のファイルを返却する（正常系）。"""
    # 準備
    spa_dir = tmp_path / "spa"
    _write_spa_dir(spa_dir)
    # 実行
    page = serve.spa_response(spa_dir, "/")
    asset = serve.spa_response(spa_dir, "/assets/app.js")
    # 検証
    assert (page.status, page.content_type, page.body) == (
        200,
        "text/html; charset=utf-8",
        b'<div id="root"></div>',
    )
    assert (asset.status, asset.content_type, asset.body) == (
        200,
        "text/javascript; charset=utf-8",
        b"console.log('app');",
    )


@pytest.mark.parametrize(
    "sub_path",
    [
        pytest.param("/assets/missing.js", id="missing"),
        pytest.param("/assets/../../secret.txt", id="dot"),
        pytest.param("/assets/%2e%2e/%2e%2e/secret.txt", id="encoded"),
    ],
)
def test_spa_response_when_outside(tmp_path: Path, sub_path: str) -> None:
    """出力に無い・外を指すパスは 404（異常系）。"""
    # 準備
    spa_dir = tmp_path / "spa"
    _write_spa_dir(spa_dir)
    (tmp_path / "secret.txt").write_text("出力の外の中身", encoding="utf-8")
    # 実行
    response = serve.spa_response(spa_dir, sub_path)
    # 検証
    assert response.status == 404
    assert response.content_type == "application/problem+json; charset=utf-8"
    assert "出力の外の中身".encode() not in response.body


def test_spa_response_when_unknown_suffix(tmp_path: Path) -> None:
    """表に無い拡張子は application/octet-stream（正常系）。"""
    # 準備
    spa_dir = tmp_path / "spa"
    _write_spa_dir(spa_dir)
    (spa_dir / "assets" / "app.js.map").write_text("{}", encoding="utf-8")
    # 実行
    response = serve.spa_response(spa_dir, "/assets/app.js.map")
    # 検証
    assert response.status == 200
    assert response.content_type == "application/octet-stream"


def test_spa_response_when_index_missing(tmp_path: Path) -> None:
    """index.html が無いと 500（異常系）。"""
    # 準備
    spa_dir = tmp_path / "spa"
    spa_dir.mkdir()
    # 実行
    response = serve.spa_response(spa_dir, "/")
    # 検証
    assert response.status == 500
    assert response.content_type == "application/problem+json; charset=utf-8"


def test_records_response(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """記録を JSON で返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    response = serve.records_response(_context(root))
    # 検証
    assert response.status == 200
    assert response.content_type == "application/json; charset=utf-8"
    assert as_dict(as_list(as_dict(cast("object", json.loads(response.body)))["decisions"])[0])["id"] == "D-1"


def test_records_response_when_file_path(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path
) -> None:
    """項目の file_path は受け取ったフォルダのパスで始まり、シンボリックリンクを解決しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("A-1", body="../docs/A-1.mark.md"))
    (root / "docs" / "A-1.mark.md").write_text("本文\n", encoding="utf-8")
    link = tmp_path / "link"
    link.symlink_to(root, target_is_directory=True)
    context = serve.ServeContext(
        root=root.resolve(),
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder({}),
        given_root=link,
    )
    # 実行
    response = serve.records_response(context)
    # 検証
    data = as_dict(cast("object", json.loads(response.body)))
    assert as_dict(as_list(data["decisions"])[0])["file_path"] == str(tmp_path / "link" / ".mindstella" / "decisions.yaml")
    assert as_dict(as_list(data["docs"])[0])["file_path"] == str(tmp_path / "link" / "docs" / "A-1.mark.md")


def test_records_cache() -> None:
    """保持した応答を返却し、捨てると作り直す（正常系）。"""
    # 準備
    calls: list[int] = []

    def _build() -> tuple[dict[str, object], bool]:
        """呼ばれた回数を数えて、保持してよい同じ記録を返却する。"""
        calls.append(1)
        return {"decisions": [{"id": "D-1"}]}, True

    cache = serve.RecordsCache()
    # 実行
    first = cache.get_or_build(_build)
    second = cache.get_or_build(_build)
    cache.discard()
    third = cache.get_or_build(_build)
    # 検証
    assert len(calls) == 2
    assert first.etag == second.etag == third.etag
    assert first.etag.startswith('W/"')


def test_records_cache_when_not_cacheable() -> None:
    """保持しないと返した応答は保持しない（正常系）。"""
    # 準備
    replies: list[tuple[dict[str, object], bool]] = [({"decisions": []}, False), ({"decisions": []}, True)]
    calls: list[int] = []

    def _build() -> tuple[dict[str, object], bool]:
        """呼ばれた回数を数えて、1 回目は保持しない、2 回目は保持してよい記録を返却する。"""
        calls.append(1)
        return replies[len(calls) - 1]

    cache = serve.RecordsCache()
    # 実行
    cache.get_or_build(_build)
    cache.get_or_build(_build)
    cache.get_or_build(_build)
    # 検証
    assert len(calls) == 2


class _GatedBuild:
    """1 回目だけ合図が来るまで止まり、呼ばれた順の記録を返却する組み立て。"""

    def __init__(self) -> None:
        """止まったことと、進めてよいことの合図を作る。"""
        self.entered = threading.Event()
        self.release = threading.Event()
        self.count = 0

    def __call__(self) -> tuple[dict[str, object], bool]:
        """呼ばれた回数を数え、合図を待って記録を返却する。"""
        self.count += 1
        order = self.count
        self.entered.set()
        self.release.wait(HTTP_TIMEOUT_SEC)
        return {"decisions": [{"id": f"D-{order}"}]}, True


def _overlapping_builds(cache: serve.RecordsCache, build: _GatedBuild) -> list[str]:
    """5 つのスレッドから重ねて呼び、それぞれの ETag を返却する。"""
    with ThreadPoolExecutor(max_workers=5) as pool:
        first = pool.submit(cache.get_or_build, build)
        assert build.entered.wait(HTTP_TIMEOUT_SEC)
        others = [pool.submit(cache.get_or_build, build) for _ in range(4)]
        # 重ねた呼び出しが待ち始めるまで置いてから進める
        time.sleep(OVERLAP_WAIT_SEC)
        build.release.set()
        return [future.result(HTTP_TIMEOUT_SEC).etag for future in [first, *others]]


def _discarded_during_build(cache: serve.RecordsCache, build: _GatedBuild) -> list[str]:
    """1 つ目の組み立ての間に捨て、その後に呼んだ 2 回の ETag を返却する。"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(cache.get_or_build, build)
        assert build.entered.wait(HTTP_TIMEOUT_SEC)
        cache.discard()
        build.release.set()
        first.result(HTTP_TIMEOUT_SEC)
    return [cache.get_or_build(build).etag, cache.get_or_build(build).etag]


@pytest.mark.parametrize(
    ("build_all", "expected_calls"),
    [
        pytest.param(_overlapping_builds, 1, id="concurrent"),
        pytest.param(_discarded_during_build, 2, id="discarded"),
    ],
)
def test_records_cache_when_concurrent(
    build_all: Callable[[serve.RecordsCache, _GatedBuild], list[str]], expected_calls: int
) -> None:
    """重なった呼び出しは 1 回だけ組み立て、組み立ての間に捨てられたら後の呼び出しで組み立て直す（正常系）。"""
    # 準備
    build = _GatedBuild()
    # 実行
    etags = build_all(serve.RecordsCache(), build)
    # 検証
    assert build.count == expected_calls
    assert len(set(etags)) == 1


def test_records_cache_when_comparing() -> None:
    """組み立ての間は変更の検知を待たせ、準備の間は待たせない（正常系）。"""
    # 準備
    cache = serve.RecordsCache()
    build = _GatedBuild()
    prepared = threading.Event()
    prepare_release = threading.Event()
    prepares: list[int] = []

    def _prepare() -> None:
        """呼ばれたことを数え、合図が来るまで止まる。"""
        prepares.append(1)
        prepared.set()
        prepare_release.wait(HTTP_TIMEOUT_SEC)

    def _compare() -> bool:
        """比較に入って抜ける。"""
        with cache.gate.comparing(wait_build=False):
            return True

    # 実行
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(cache.get_or_build, build, _prepare)
        assert prepared.wait(HTTP_TIMEOUT_SEC)
        compared_while_preparing = pool.submit(_compare).result(HTTP_TIMEOUT_SEC)
        prepare_release.set()
        assert build.entered.wait(HTTP_TIMEOUT_SEC)
        comparing = pool.submit(_compare)
        time.sleep(OVERLAP_WAIT_SEC)
        compared_while_building = comparing.done()
        build.release.set()
        compared_after = comparing.result(HTTP_TIMEOUT_SEC)
        first.result(HTTP_TIMEOUT_SEC)
    cache.get_or_build(build, _prepare)
    # 検証
    assert compared_while_preparing is True
    assert compared_while_building is False
    assert compared_after is True
    assert (len(prepares), build.count) == (1, 1)


def test_records_response_when_not_modified(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """弱い比較で 304（正常系）。"""
    # 準備
    context = _context(make_workspace(make_item("D-1")))
    first = serve.records_response(context)
    etag = first.headers["ETag"]
    # 実行
    response = serve.records_response(context, if_none_match=etag.removeprefix("W/"))
    # 検証
    assert response.status == 304
    assert response.body == b""


def test_records_response_when_schema_mismatch(tmp_path: Path) -> None:
    """スキーマに合わなければ 422（正常系）。"""

    def _read(root: Path, **kwargs: object) -> dict[str, object]:
        """スキーマに合わないエラーを送出する。"""
        raise SchemaMismatchError(lines=["decisions.yaml: items[0].status: 理由"])

    # 実行
    response = serve.records_response(_context(tmp_path), read=_read)
    # 検証
    assert response.status == 422
    assert as_dict(cast("object", json.loads(response.body)))["detail"] == "decisions.yaml: items[0].status: 理由"


def test_records_response_when_workspace_removed(tmp_path: Path) -> None:
    """config.yaml が無くなったら 422（正常系）。"""

    def _read(root: Path, **kwargs: object) -> dict[str, object]:
        """ワークスペースが無いエラーを送出する。"""
        msg = "ワークスペースがありません"
        raise WorkspaceNotFoundError(msg)

    # 実行
    response = serve.records_response(_context(tmp_path), read=_read)
    # 検証
    assert response.status == 422


def test_records_response_when_settings_changed(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object]
) -> None:
    """通った設定は記録し、崩れた設定では記録した設定で返却する（正常系）。"""
    # 準備
    root = make_workspace()
    context = _context(root, {**valid_settings, "display": {"visible_kinds": ["decisions"]}})
    # 実行（通る設定と崩れた設定を、この順に読み込む）
    write_yaml(
        root / RECORD_DIR / "config.yaml",
        {**valid_settings, "display": {"visible_kinds": ["tasks"]}},
    )
    first = serve.records_response(context)
    held_after_first = context.settings.current().get("display", {}).get("visible_kinds")
    write_yaml(
        root / RECORD_DIR / "config.yaml",
        {**valid_settings, "display": {"visible_kinds": ["rainbow"]}},
    )
    # 変更の検知が書き換えを見つけたときと同じく、保持した応答を捨てる
    context.records_cache.discard()
    second = serve.records_response(context)
    # 検証
    first_payload = as_dict(cast("object", json.loads(first.body)))
    second_payload = as_dict(cast("object", json.loads(second.body)))
    assert first.status == 200
    assert as_dict(as_dict(first_payload["settings"])["display"])["visible_kinds"] == ["tasks"]
    assert first_payload["settings_problem"] is None
    assert held_after_first == ["tasks"]
    assert second.status == 200
    assert as_dict(as_dict(second_payload["settings"])["display"])["visible_kinds"] == ["tasks"]
    assert as_str(as_list(second_payload["settings_problem"])[0]).startswith("config.yaml: display.visible_kinds")


@pytest.mark.parametrize(
    ("file_name", "text", "changes"),
    [
        pytest.param(".mindstella/decisions.yaml", "items: []\n", True, id="rewrite_yaml"),
        pytest.param("docs/D-1.mark.md", "本文\n", True, id="add_body"),
        pytest.param(".mindstella/threads.yaml", "items: []\n", True, id="add_threads"),
        pytest.param(".mindstella/comments.yaml", "seq: 0\nitems: []\n", False, id="add_comments"),
        pytest.param(".mindstella/drafts.yaml", "items: []\n", False, id="add_drafts"),
        pytest.param(".mindstella/.mindstella.lock", "", False, id="add_lock_file"),
    ],
)
def test_workspace_signature(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    file_name: str,
    text: str,
    *,
    changes: bool,
) -> None:
    """書き換え・追加する・削除するでマーカーが変わり、ロックのファイルでは変わらない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = serve.workspace_signature(root)
    # 実行
    (root / file_name).write_text(text, encoding="utf-8")
    after = serve.workspace_signature(root)
    # 検証
    assert (after != before) is changes


@pytest.mark.parametrize(
    ("file_name", "text", "changes"),
    [
        pytest.param(
            ".mindstella/changes.yaml",
            "last_seq: 0\nsets: []\npending:\n  added: []\n  changed: []\n",
            True,
            id="add_changes",
        ),
        pytest.param(".mindstella/.mindstella-opened", FIRST_OPENED, False, id="add_opened"),
    ],
)
def test_workspace_signature_with_changes(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    file_name: str,
    text: str,
    *,
    changes: bool,
) -> None:
    """まとまりは確認して、前回開いた日時は見ない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = serve.workspace_signature(root)
    # 実行
    (root / file_name).write_text(text, encoding="utf-8")
    after = serve.workspace_signature(root)
    # 検証
    assert (after != before) is changes


@pytest.mark.parametrize(
    "file_name",
    [
        pytest.param("A-1.html", id="rewrite_html_body"),
        pytest.param("A-2.html", id="add_html_body"),
    ],
)
def test_workspace_signature_with_html_body(
    make_workspace: MakeWorkspace, make_item: MakeItem, file_name: str
) -> None:
    """HTML の本文の書き換えでもマーカーが変わる（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": "<p>前</p>\n"})
    before = serve.workspace_signature(root)
    target = root / "docs" / file_name
    # 実行
    target.write_text("<p>書き換えた後の本文</p>\n", encoding="utf-8")
    after = serve.workspace_signature(root)
    # 検証
    assert after != before


@pytest.mark.parametrize(
    ("file_name", "content"),
    [
        pytest.param("docs/parts/overview.mark.md", b"# overview rewritten\n", id="rewrite_part"),
        pytest.param("files/prompt.txt", b"prompt rewritten\n", id="rewrite_files_text"),
        pytest.param("docs/parts/new.mark.md", b"# new\n", id="add_part"),
    ],
)
def test_workspace_signature_with_include_targets(
    make_workspace: MakeWorkspace, make_item: MakeItem, file_name: str, content: bytes
) -> None:
    """取り込み先の書き換えでもマーカーが変わる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / "docs" / "parts").mkdir(parents=True)
    (root / "docs" / "parts" / "overview.mark.md").write_bytes(b"# overview\n")
    (root / "files").mkdir()
    (root / "files" / "prompt.txt").write_bytes(b"prompt\n")
    before = serve.workspace_signature(root)
    # 実行
    (root / file_name).write_bytes(content)
    after = serve.workspace_signature(root)
    # 検証
    assert after != before


@pytest.mark.parametrize(
    ("file_name", "content"),
    [
        pytest.param("files/jobs/out.mp4", b"\x00" * 64, id="rewrite_mp4"),
        pytest.param("files/voice.wav", b"\x00" * 64, id="rewrite_wav"),
        pytest.param("files/shot.png", b"\x00" * 64, id="rewrite_png"),
        pytest.param("files/meta.json", b'{"step": 2, "done": false}', id="rewrite_json"),
        pytest.param("files/jobs/new.mp4", b"\x00" * 8, id="add_mp4"),
    ],
)
def test_workspace_signature_without_media(
    make_workspace: MakeWorkspace, make_item: MakeItem, file_name: str, content: bytes
) -> None:
    """files/ の動画・音声・画像の書き換えではマーカーが変わらない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / "files" / "jobs").mkdir(parents=True)
    (root / "files" / "jobs" / "out.mp4").write_bytes(b"\x00" * 8)
    (root / "files" / "voice.wav").write_bytes(b"\x00" * 8)
    (root / "files" / "shot.png").write_bytes(b"\x00" * 8)
    (root / "files" / "meta.json").write_bytes(b'{"step": 1}')
    before = serve.workspace_signature(root)
    # 実行
    (root / file_name).write_bytes(content)
    after = serve.workspace_signature(root)
    # 検証
    assert after == before


def test_workspace_signature_with_edits(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """保存待ちの編集の書き換えでもマーカーが変わる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = serve.workspace_signature(root)
    # 実行
    (root / RECORD_DIR / "edits.yaml").write_text(
        "seq: 0\nnew_seq: 0\nitems: []\n", encoding="utf-8"
    )
    after = serve.workspace_signature(root)
    # 検証
    assert after != before


def test_workspace_signature_with_favorites(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """お気に入りの書き換えでもマーカーが変わる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = serve.workspace_signature(root)
    # 実行
    (root / RECORD_DIR / "favorites.yaml").write_text(
        "items:\n- id: D-1\n  added: '2026-11-28T00:00:00+00:00'\n", encoding="utf-8"
    )
    after = serve.workspace_signature(root)
    # 検証
    assert after != before


# CLAUDE.md の本文
RULE_R1 = "| 区分 | ルール |\n| --- | --- |\n| 検討事項 | 案は 3 つまで |\n"


@pytest.fixture
def claude_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """組織の設定の CLAUDE.md とホームを、テストごとの一時フォルダに向ける。"""
    monkeypatch.setattr("mindstella.shared.claude_md.claude_md.MANAGED_FILE", tmp_path / "etc" / "CLAUDE.md")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def _claude_md_id(path: Path) -> str:
    """直下の 2 つ以外の CLAUDE.md の ID。"""
    return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:12]


@pytest.mark.usefixtures("claude_home")
def test_claude_md_list_response(make_workspace: MakeWorkspace) -> None:
    """検索の一覧を返却し、本文を含めない（正常系）。"""
    # 準備
    root = make_workspace().resolve()
    ancestor = root.parent / "CLAUDE.md"
    ancestor.write_text(RULE_R1, encoding="utf-8")
    (root / "CLAUDE.local.md").write_text(RULE_R1, encoding="utf-8")
    context = _context(root)
    # 実行（書き換えの鍵を先に取っておく）
    with context.write_lock:
        response = serve.claude_md_list_response(context)
    # 検証
    assert response.status == 200
    files = as_dicts(as_dict(cast("object", json.loads(response.body)))["files"])
    assert [(file["id"], file["path"], file["status"]) for file in files] == [
        (_claude_md_id(ancestor), str(ancestor), "ok"),
        ("workspace", str(root / "CLAUDE.md"), "missing"),
        ("local", str(root / "CLAUDE.local.md"), "ok"),
    ]
    assert "案は 3 つまで" not in response.body.decode()


@pytest.mark.usefixtures("claude_home")
@pytest.mark.parametrize(
    ("name", "body", "content", "status"),
    [
        pytest.param("workspace", RULE_R1.encode(), RULE_R1, "ok", id="linked"),
        pytest.param("ancestor", RULE_R1.encode(), RULE_R1, "ok", id="ancestor"),
        pytest.param("local", None, None, "missing", id="missing"),
        pytest.param("ancestor", b"\xff\xfe\x00broken", None, "unreadable", id="unreadable"),
    ],
)
def test_claude_md_response(
    make_workspace: MakeWorkspace, name: str, body: bytes | None, content: str | None, status: str
) -> None:
    """ID が指すファイルの本文を返却する（正常系）。"""
    # 準備
    root = make_workspace().resolve()
    ancestor = root.parent / "CLAUDE.md"
    original = root.parent / "original.md"
    (root / "CLAUDE.md").symlink_to(original)
    if body is not None:
        {"workspace": original, "ancestor": ancestor}[name].write_bytes(body)
    file_id = _claude_md_id(ancestor) if name == "ancestor" else name
    # 実行
    response = serve.claude_md_response(_context(root), file_id)
    # 検証
    assert response.status == 200
    data = as_dict(cast("object", json.loads(response.body)))
    assert data["content"] == content
    assert (as_dict(data["file"])["id"], as_dict(data["file"])["status"]) == (file_id, status)


@pytest.mark.usefixtures("claude_home")
@pytest.mark.parametrize(
    "file_id",
    [
        pytest.param("0123456789ab", id="unknown"),
        pytest.param("", id="empty"),
        pytest.param("local/x", id="nested"),
        pytest.param("../CLAUDE.md", id="parent"),
    ],
)
def test_claude_md_response_when_unknown(make_workspace: MakeWorkspace, file_id: str) -> None:
    """一覧に無い ID は 404（異常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    response = serve.claude_md_response(_context(root), file_id)
    # 検証
    assert (response.status, response.content_type) == (404, "application/problem+json; charset=utf-8")
    assert str(root.parent) not in as_str(as_dict(cast("object", json.loads(response.body)))["detail"])


class _ScriptedSignature:
    """決めたマーカーを順に返却する、書き換えのマーカーを作る代わりの関数。"""

    def __init__(self, *values: str) -> None:
        """返却するマーカーを順に並べる。"""
        self._values = iter(values)

    def __call__(self, root: Path) -> str:
        """次のマーカーを返却する。"""
        return next(self._values)


class _SteppingClock:
    """呼ばれるたびに決めた秒数ずつ進む、単調な時計の代わりの関数。"""

    def __init__(self, step: float) -> None:
        """進める秒数を決める。"""
        self._step = step
        self._now = 0.0

    def __call__(self) -> float:
        """時計を進めて、今の時刻を返却する。"""
        self._now += self._step
        return self._now


def _recording_write(
    written: list[bytes], *, fail_on_call: int, error: type[Exception]
) -> Callable[[bytes], None]:
    """書き込んだものを記録し、fail_on_call 回目の呼び出しで error を送出する関数を作る。"""

    def _write(chunk: bytes) -> None:
        """fail_on_call 回目なら失敗し、それまでは書き込んだものを記録する。"""
        # 失敗させる呼び出しの番
        if len(written) + 1 == fail_on_call:
            raise error
        written.append(chunk)

    return _write


def test_stream_events(tmp_path: Path) -> None:
    """マーカーが変わったときだけ changed を書き込む（正常系）。"""
    # 準備
    written: list[bytes] = []
    write = _recording_write(written, fail_on_call=2, error=BrokenPipeError)
    # 実行
    serve.stream_events(
        tmp_path,
        write,
        serve.EventBaseline(signature="a", session=None),
        sleep=lambda seconds: None,
        clock=_SteppingClock(0.25),
        signature=_ScriptedSignature("a", "b", "b", "c"),
    )
    # 検証
    assert written == [b"event: changed\ndata: b\n\n"]


def test_stream_events_when_idle(tmp_path: Path) -> None:
    """変わらないまま 15 秒経つと保つための行を書き込む（正常系）。"""
    # 準備
    written: list[bytes] = []
    write = _recording_write(written, fail_on_call=2, error=ConnectionResetError)
    # 実行
    serve.stream_events(
        tmp_path,
        write,
        serve.EventBaseline(signature="a", session=None),
        sleep=lambda seconds: None,
        clock=_SteppingClock(5),
        signature=lambda root: "a",
    )
    # 検証
    assert written == [b": keepalive\n\n"]


def _post_body(**fields: object) -> bytes:
    """送信の要求の本文（JSON）を作る。"""
    return json.dumps(fields, ensure_ascii=False).encode("utf-8")


# レビュー中のコメントと下書きの YAML（comments_response の入力）
COMMENTS_TEXT = (
    "seq: 1\nitems:\n  - id: C-1\n    target: D-1\n    body: 案 A にする\n"
    "    created: '2026-10-01T00:00:00+00:00'\n"
)
DRAFTS_TEXT = (
    "items:\n  - target: D-1\n    body: 案 B も見たい\n    updated: '2026-10-01T00:00:00+00:00'\n"
)


@pytest.mark.parametrize(
    ("raw_files", "expected_titles", "expected_draft_count"),
    [
        pytest.param(
            {"comments.yaml": COMMENTS_TEXT, "drafts.yaml": DRAFTS_TEXT},
            ["問い"],
            1,
            id="comments_and_drafts",
        ),
        pytest.param({}, [], 0, id="no_files"),
    ],
)
def test_comments_response(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    raw_files: dict[str, str],
    expected_titles: list[str],
    expected_draft_count: int,
) -> None:
    """レビュー中と下書きを返却する。無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="問い"), raw_files=raw_files)
    # 実行
    response = serve.comments_response(root)
    # 検証
    assert response.status == 200
    assert response.content_type == "application/json; charset=utf-8"
    payload = as_dict(cast("object", json.loads(response.body)))
    assert [item["target_title"] for item in as_dicts(payload["items"])] == expected_titles
    assert len(as_list(payload["drafts"])) == expected_draft_count


def test_comments_response_when_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """崩れたファイルは 422（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"comments.yaml": "items: [\n"})
    # 実行
    response = serve.comments_response(root)
    # 検証
    assert response.status == 422


@pytest.mark.parametrize(
    ("status", "handled", "expected_body"),
    [
        pytest.param(201, {"ok": True}, b'{"ok": true}', id="created"),
        pytest.param(204, None, b"", id="no_content"),
    ],
)
def test_write_response(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    status: int,
    handled: dict[str, object] | None,
    expected_body: bytes,
) -> None:
    """処理の結果を指定のステータスで返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    calls: list[tuple[Path, dict[str, object]]] = []

    def _handle(root: Path, data: dict[str, object]) -> dict[str, object] | None:
        """呼ばれた引数を記録して、決めた結果を返却する。"""
        calls.append((root, data))
        return handled

    # 実行
    response = serve.write_response(
        _context(root),
        content_type="application/json",
        origin=None,
        body=_post_body(a=1),
        handle=_handle,
        status=status,
    )
    # 検証
    assert response.status == status
    assert response.body == expected_body
    assert calls == [(root, {"a": 1})]


@pytest.mark.parametrize(
    ("content_type", "origin", "body", "expected_status"),
    [
        pytest.param("text/plain", None, _post_body(a=1), 415, id="content_type"),
        pytest.param(
            "application/json", "https://attacker.example", _post_body(a=1), 403, id="origin"
        ),
        pytest.param("application/json", None, b"[1]", 400, id="not_object"),
        pytest.param("application/json", None, b"{", 400, id="not_json"),
    ],
)
def test_write_response_when_rejected(
    tmp_path: Path, content_type: str, origin: str | None, body: bytes, expected_status: int
) -> None:
    """構造・送信元の誤りは処理を呼ばずに問題の応答（正常系）。"""
    # 準備
    calls: list[tuple[Path, dict[str, object]]] = []

    def _handle(root: Path, data: dict[str, object]) -> dict[str, object] | None:
        """呼ばれたら記録する（呼ばれないはず）。"""
        calls.append((root, data))
        return None

    # 実行
    response = serve.write_response(
        _context(tmp_path),
        content_type=content_type,
        origin=origin,
        body=body,
        handle=_handle,
        status=201,
    )
    # 検証
    assert response.status == expected_status
    assert response.content_type == "application/problem+json; charset=utf-8"
    assert calls == []


def _handle_succeeding(root: Path, data: dict[str, object]) -> dict[str, object] | None:
    """処理が成功したとして、本文を返却する。"""
    return {"ok": True}


def _handle_conflicting(root: Path, data: dict[str, object]) -> dict[str, object] | None:
    """箇所が合わないとして、CommentConflictError を送出する。"""
    msg = "箇所が合いません"
    raise CommentConflictError(msg)


@pytest.mark.parametrize(
    (
        "handle",
        "expected_status",
        "expected_entered",
        "expected_after_bodies",
        "expected_lock_free",
    ),
    [
        pytest.param(_handle_succeeding, 201, True, [{"ok": True}], [True], id="succeeded"),
        pytest.param(_handle_conflicting, 409, False, [], [], id="conflict"),
    ],
)
def test_write_response_when_after(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    handle: Callable[[Path, dict[str, object]], dict[str, object] | None],
    expected_status: int,
    *,
    expected_entered: bool,
    expected_after_bodies: list[dict[str, object]],
    expected_lock_free: list[bool],
) -> None:
    """鍵を解除した後に after を呼び、その結果を返却する（正常系）。"""
    # 準備
    context = _context(make_workspace(make_item("D-1")))
    after_bodies: list[dict[str, object]] = []
    lock_free: list[bool] = []

    def _after(body: dict[str, object]) -> dict[str, object]:
        """呼ばれたときに書き換えの鍵が取れるかと受けた本文を記録し、entered を追加した本文を返却する。"""
        acquired = context.write_lock.acquire(blocking=False)
        lock_free.append(acquired)
        if acquired:
            context.write_lock.release()
        after_bodies.append(body)
        return {**body, "entered": True}

    # 実行
    response = serve.write_response(
        context,
        content_type="application/json",
        origin=None,
        body=_post_body(a=1),
        handle=handle,
        status=201,
        after=_after,
    )
    # 検証
    assert response.status == expected_status
    assert (b'"entered": true' in response.body) is expected_entered
    assert after_bodies == expected_after_bodies
    assert lock_free == expected_lock_free


def _handle_returning_status(root: Path, data: dict[str, object]) -> tuple[dict[str, object], int]:
    """処理が本文とステータスコードの組を返却する。"""
    return {"id": "E-1"}, 200


def test_write_response_when_status_returned(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """処理が返却したステータスコードで返却する（正常系）。"""
    # 準備
    context = _context(make_workspace(make_item("D-1")))
    # 実行
    response = serve.write_response(
        context,
        content_type="application/json",
        origin=None,
        body=_post_body(a=1),
        handle=_handle_returning_status,
        status=201,
    )
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == {"id": "E-1"}


THREADS_TEXT = (
    "items:\n"
    "  - id: TH-1\n    status: open\n    tags: []\n    summary: null\n    target: D-1\n"
    "    events: []\n"
    "    posts:\n"
    "      - {id: TH-1-1, author: user, body: 本文, created: '2026-10-12T01:00:00+00:00',"
    " read: false, seen: true, taken: null}\n"
)


@pytest.mark.parametrize(
    ("raw_files", "expected_titles"),
    [
        pytest.param({"threads.yaml": THREADS_TEXT}, ["問い"], id="with_thread"),
        pytest.param({}, [], id="no_file"),
    ],
)
def test_threads_response(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    raw_files: dict[str, str],
    expected_titles: list[str],
) -> None:
    """スレッドを返却する。無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="問い"), raw_files=raw_files)
    url, _started = registry.start(root)
    # 実行
    response = serve.threads_response(root)
    with _client(registry) as client:
        served = client.get(f"{_base_of(url)}/api/threads")
    cache_control = served.headers["Cache-Control"]
    # 検証
    assert response.status == 200
    assert response.content_type == "application/json; charset=utf-8"
    payload = as_dict(cast("object", json.loads(response.body)))
    assert [thread["target_title"] for thread in as_dicts(payload["threads"])] == expected_titles
    assert cache_control == "no-store"


def test_threads_response_when_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """崩れたスレッドのファイルは 422（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"threads.yaml": "items: [\n"})
    # 実行
    response = serve.threads_response(root)
    # 検証
    assert response.status == 422
    assert "threads.yaml: " in as_str(as_dict(cast("object", json.loads(response.body)))["detail"])


def test_patch_thread_status(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """利用者のクローズを理由つきで書き込み、取り込み待ちを残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1")))
    # 実行
    result = serve.patch_thread_status(root, "TH-1", {"status": "closed", "reason": "案 A で決着"})
    # 検証
    assert result == {"id": "TH-1", "status": "closed", "kept": False, "changed": True}
    saved = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))))
    thread = as_dict(as_list(saved["items"])[0])
    assert as_dict(as_list(thread["events"])[-1])["author"] == "user"
    assert as_dict(as_list(thread["posts"])[0])["taken"] is None


def _patch_outcome(root: Path, thread_id: str, data: dict[str, object]) -> str:
    """patch_thread_status を呼び、結果の changed か、送出した例外の名前を文字列で返却する。"""
    try:
        return f"changed={serve.patch_thread_status(root, thread_id, data)['changed']}"
    except MindmapError as error:
        return type(error).__name__


@pytest.mark.parametrize(
    ("thread_id", "data", "expected"),
    [
        pytest.param("TH-1", {"status": "open"}, "changed=False", id="same_status"),
        pytest.param("TH-1", {}, "ArgumentError", id="status_missing"),
        pytest.param(
            "TH-1", {"status": "closed", "reason": "あ" * 401}, "ArgumentError", id="long_reason"
        ),
        pytest.param("TH-9", {"status": "closed"}, "ThreadNotFoundError", id="not_found"),
    ],
)
def test_patch_thread_status_when_same_or_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_id: str,
    data: dict[str, object],
    expected: str,
) -> None:
    """既にその状態なら変えず、構造の誤りと無い ID は断る（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行
    outcome = _patch_outcome(root, thread_id, data)
    # 検証
    assert outcome == expected
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


# AI の返信が利用者の未読のスレッド
UNSEEN_THREADS_TEXT = (
    "items:\n"
    "  - id: TH-1\n    status: open\n    tags: []\n    summary: null\n    events: []\n"
    "    posts:\n"
    "      - {id: TH-1-1, author: ai, body: 返信, created: '2026-10-12T01:00:00+00:00',"
    " read: true, seen: false}\n"
)

# 書き込みから seen を削除して、スキーマに合わなくしたスレッド
UNSEEN_THREADS_WITHOUT_SEEN_TEXT = UNSEEN_THREADS_TEXT.replace(", seen: false", "")


def _count_lock_calls(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """serve.workspace_lock を、呼ばれたワークスペースを記録して本物の鍵を取る関数に差し替え、記録する入れ物を返却する。"""
    calls: list[Path] = []
    original = serve.workspace_lock

    @contextlib.contextmanager
    def _counting(
        root: Path,
        process_lock: threading.Lock,
        *,
        create: bool = False,
        require: Callable[[Path], None] = store.require_workspace,
    ) -> Generator[None]:
        """呼ばれたワークスペースを記録してから、本物の鍵を取る。"""
        calls.append(root)
        with original(root, process_lock, create=create, require=require):
            yield

    monkeypatch.setattr(serve, "workspace_lock", _counting)
    return calls


def test_seen_response(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """未読を既読にして ID を返却する（正常系）。"""
    # 準備
    direct = make_workspace(make_item("D-1"), name="direct")
    served = make_workspace(make_item("D-1"), name="served")
    thread = make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", seen=False))
    write_threads(direct, thread)
    write_threads(served, thread)
    url, _started = registry.start(served)
    # 実行
    response = serve.seen_response(_context(direct), "TH-1", origin=None)
    with _client(registry) as client:
        over_http = client.post(f"{_base_of(url)}/api/threads/TH-1/seen")
    cache_control = over_http.headers["Cache-Control"]
    http_status = over_http.status_code
    http_payload = cast("object", over_http.json())
    # 検証
    assert response.status == 200
    assert response.content_type == "application/json; charset=utf-8"
    assert cast("object", json.loads(response.body)) == {"id": "TH-1", "seen": ["TH-1-2"]}
    assert (http_status, http_payload, cache_control) == (
        200,
        {"id": "TH-1", "seen": ["TH-1-2"]},
        "no-store",
    )
    saved = as_dict(cast("object", yaml.safe_load((direct / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))))
    assert [post["seen"] for post in as_dicts(as_dict(as_list(saved["items"])[0])["posts"])] == [True, True]


def test_seen_response_when_nothing_unseen(
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """未読が無ければ鍵を取らず書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", seen=True)))
    path = root / RECORD_DIR / "threads.yaml"
    os.utime(path, (OLD_MTIME_SEC, OLD_MTIME_SEC))
    mtime_before = path.stat().st_mtime_ns
    lock_calls = _count_lock_calls(monkeypatch)
    # 実行
    response = serve.seen_response(_context(root), "TH-1", origin=None)
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == {"id": "TH-1", "seen": []}
    assert lock_calls == []
    assert path.stat().st_mtime_ns == mtime_before


@pytest.mark.parametrize(
    ("origin", "thread_id", "threads_text", "expected_status", "expected_detail"),
    [
        pytest.param(
            "https://attacker.example", "TH-1", UNSEEN_THREADS_TEXT, 403, "", id="origin"
        ),
        pytest.param(None, "TH-9", UNSEEN_THREADS_TEXT, 404, "TH-9", id="not_found"),
        pytest.param(
            None,
            "TH-1",
            UNSEEN_THREADS_WITHOUT_SEEN_TEXT,
            422,
            "threads.yaml: ",
            id="schema_mismatch",
        ),
    ],
)
def test_seen_response_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    origin: str | None,
    thread_id: str,
    threads_text: str,
    expected_status: int,
    expected_detail: str,
) -> None:
    """送信元の違い・無い ID・崩れたファイルは書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"threads.yaml": threads_text})
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行
    response = serve.seen_response(_context(root), thread_id, origin=origin)
    # 検証
    assert response.status == expected_status
    assert response.content_type == "application/problem+json; charset=utf-8"
    assert expected_detail in as_str(as_dict(cast("object", json.loads(response.body)))["detail"])
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


@pytest.mark.parametrize(
    ("origin", "comment_id", "expected_status", "expected_remaining", "expected_deleted"),
    [
        pytest.param(None, "C-2", 200, ["C-1"], ("C-2", 1), id="deleted"),
        pytest.param(
            "https://attacker.example", "C-2", 403, ["C-1", "C-2"], (None, None), id="origin"
        ),
        pytest.param(None, "C-9", 404, ["C-1", "C-2"], (None, None), id="not_found"),
    ],
)
def test_delete_response(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    origin: str | None,
    comment_id: str,
    expected_status: int,
    expected_remaining: list[str],
    expected_deleted: tuple[str | None, int | None],
) -> None:
    """削除して中身を返却し、送信元が違えば削除しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"), make_comment("C-2"))
    # 実行
    response = serve.delete_response(_context(root), origin=origin, comment_id=comment_id)
    # 検証
    assert response.status == expected_status
    payload = as_dict(cast("object", json.loads(response.body)))
    assert (payload.get("id"), payload.get("count")) == expected_deleted
    saved = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))[
        "items"
    ])
    assert [item["id"] for item in saved] == expected_remaining


def test_delete_response_when_choice(
    make_workspace: MakeWorkspace, make_item: MakeItem, write_comments: WriteComments
) -> None:
    """案の選択を削除すると選んだ案を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}])
    )
    write_comments(
        root,
        {"id": "C-1", "target": "D-1", "choice": {"key": "B"}, "created": "2026-10-01T00:00:00+00:00"},
    )
    # 実行
    response = serve.delete_response(_context(root), origin=None, comment_id="C-1")
    # 検証
    assert response.status == 200
    payload = as_dict(cast("object", json.loads(response.body)))
    assert payload["choice"] == {"key": "B"}
    assert payload["body"] is None


# 保存待ちの編集（E-1: D-1 の answer）を持つ edits.yaml と、壊れた edits.yaml
EDITS_TEXT = (
    "seq: 1\nnew_seq: 0\nitems:\n"
    "  - {id: E-1, target: D-1, op: set, key: answer, value: 案 A, before: null,"
    " base: '2026-10-01T00:00:00+00:00', created: '2026-10-01T00:00:00+00:00'}\n"
)


@pytest.mark.parametrize(
    ("text", "expected_status", "expected_count"),
    [
        pytest.param(EDITS_TEXT, 200, 1, id="edits"),
        pytest.param("items: [\n", 422, None, id="broken"),
    ],
)
def test_edits_response(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    text: str,
    expected_status: int,
    expected_count: int | None,
) -> None:
    """保存待ちの編集を返却し、壊れたファイルは 422（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"edits.yaml": text})
    # 実行
    response = serve.edits_response(root)
    # 検証
    assert response.status == expected_status
    assert as_dict(cast("object", json.loads(response.body))).get("count") == expected_count


@pytest.mark.parametrize(
    ("origin", "edit_id", "expected_status", "expected_removed", "expected_remaining"),
    [
        pytest.param(None, "E-1", 200, ["E-1"], [], id="removed"),
        pytest.param("https://attacker.example", "E-1", 403, None, ["E-1"], id="origin_mismatch"),
        pytest.param(None, "E-9", 404, None, ["E-1"], id="not_found"),
    ],
)
def test_edit_delete_response(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    origin: str | None,
    edit_id: str,
    expected_status: int,
    expected_removed: list[str] | None,
    expected_remaining: list[str],
) -> None:
    """取り消し、送信元の誤り・無い ID は問題の応答（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(root, make_edit("E-1"))
    # 実行
    response = serve.edit_delete_response(_context(root), origin=origin, edit_id=edit_id)
    # 検証
    assert response.status == expected_status
    assert as_dict(cast("object", json.loads(response.body))).get("removed") == expected_removed
    saved = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "edits.yaml").read_text(encoding="utf-8"))))
    assert [item["id"] for item in as_dicts(saved["items"])] == expected_remaining


def _no_rewrite(root: Path) -> None:
    """保存待ちを溜めた後に、ワークスペースを書き換えない。"""


def _rewrite_title_of_d1(root: Path) -> None:
    """保存待ちを溜めた後に、MCP のツールの書き込みで D-1 のタイトルを書き換える。"""
    ai_update(root, "D-1", {"title": "AI が書き換えた題"})


@pytest.mark.parametrize(
    ("origin", "rewrite", "expected_status", "expected_changed", "expected_blocked"),
    [
        pytest.param(None, _no_rewrite, 200, ["D-1"], [], id="saved"),
        pytest.param("https://attacker.example", _no_rewrite, 403, None, [], id="origin_mismatch"),
        pytest.param(
            None, _rewrite_title_of_d1, 409, None, [("E-1", "changed")], id="item_changed"
        ),
    ],
)
def test_edits_save_response(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    origin: str | None,
    rewrite: Callable[[Path], None],
    expected_status: int,
    expected_changed: list[str] | None,
    expected_blocked: list[tuple[str, str]],
) -> None:
    """保存し、送信元の誤り・書き込めない編集は問題の応答（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(root, make_edit("E-1"))
    rewrite(root)
    # 実行
    response = serve.edits_save_response(_context(root), origin=origin)
    # 検証
    assert response.status == expected_status
    payload = as_dict(cast("object", json.loads(response.body)))
    assert payload.get("changed") == expected_changed
    assert [(entry["id"], entry["reason"]) for entry in as_dicts(payload.get("blocked", []))] == (
        expected_blocked
    )


@pytest.mark.parametrize(
    ("build_error", "expected_status", "expected_stale"),
    [
        pytest.param(lambda: CommentInvalidError("body: 空です"), 400, None, id="invalid"),
        pytest.param(
            lambda: errors.SettingsInvalidError("visible_kinds: 選べません"),
            400,
            None,
            id="settings_invalid",
        ),
        pytest.param(
            lambda: errors.ArgumentError("status", "open か closed を渡してください"),
            400,
            None,
            id="argument",
        ),
        pytest.param(
            lambda: ItemNotFoundError("項目がありません: D-99"), 404, None, id="item_not_found"
        ),
        pytest.param(
            lambda: CommentNotFoundError("コメントがありません: C-9"),
            404,
            None,
            id="comment_not_found",
        ),
        pytest.param(
            lambda: errors.ThreadNotFoundError("スレッドがありません: TH-9"),
            404,
            None,
            id="thread_not_found",
        ),
        pytest.param(
            lambda: errors.ThreadKeepRejectedError("スレッド TH-1 は残せません"),
            409,
            None,
            id="thread_keep_rejected",
        ),
        pytest.param(
            lambda: CommentConflictError(
                "箇所が合わないコメントがあります", stale=[("C-2", "理由")]
            ),
            409,
            [{"id": "C-2", "reason": "理由"}],
            id="conflict",
        ),
        pytest.param(
            lambda: SchemaMismatchError(["comments.yaml: items[0]: body がありません"]),
            422,
            None,
            id="schema_mismatch",
        ),
        pytest.param(
            lambda: WriteFailedError("書き込めませんでした: comments.yaml"), 500, None, id="write"
        ),
    ],
)
def test_error_response(
    build_error: Callable[[], MindmapError],
    expected_status: int,
    expected_stale: list[dict[str, str]] | None,
) -> None:
    """種類ごとのステータスコード（正常系）。"""
    # 準備
    error = build_error()
    # 実行
    response = serve.error_response(error)
    # 検証
    payload = as_dict(cast("object", json.loads(response.body)))
    assert response.status == expected_status
    assert error.args[0] in payload["detail"]
    assert payload.get("stale") == expected_stale


def _blocked_edit() -> errors.BlockedEdit:
    """書き込めない編集。"""
    return errors.BlockedEdit(id="E-1", reason="referenced", detail="理由", refs=["D-2"])


@pytest.mark.parametrize(
    ("build_error", "expected_status", "expected_blocked"),
    [
        pytest.param(lambda: errors.EditInvalidError("op: 合いません"), 400, None, id="invalid"),
        pytest.param(
            lambda: errors.EditNotFoundError("編集がありません: E-9"), 404, None, id="not_found"
        ),
        pytest.param(
            lambda: errors.EditConflictError("案 A が既にあります"), 409, None, id="conflict"
        ),
        pytest.param(
            lambda: errors.EditsBlockedError(
                "1 件の編集を書き込めないため、何も保存していません。",
                blocked=[_blocked_edit()],
            ),
            409,
            [{"id": "E-1", "reason": "referenced", "detail": "理由", "refs": ["D-2"]}],
            id="blocked",
        ),
    ],
)
def test_error_response_when_edits(
    build_error: Callable[[], MindmapError],
    expected_status: int,
    expected_blocked: list[dict[str, object]] | None,
) -> None:
    """保存待ちの編集のエラーのステータスコード（正常系）。"""
    # 準備
    error = build_error()
    # 実行
    response = serve.error_response(error)
    # 検証
    payload = as_dict(cast("object", json.loads(response.body)))
    assert response.status == expected_status
    assert error.args[0] in payload["detail"]
    assert payload.get("blocked") == expected_blocked


def test_settings_holder() -> None:
    """accept は回数を変えず、reload だけが進める（正常系）。"""
    # 準備
    holder = serve.SettingsHolder({"summary": "a"})
    # 実行
    first = (holder.current(), holder.revision())
    holder.accept({"summary": "b"})
    second = (holder.current(), holder.revision())
    holder.reload({"summary": "c"})
    third = (holder.current(), holder.revision())
    # 検証
    assert first == ({"summary": "a"}, 0)
    assert second == ({"summary": "b"}, 0)
    assert third == ({"summary": "c"}, 1)


@pytest.mark.parametrize(
    (
        "visible_kinds",
        "origin",
        "expected_status",
        "expected_kinds",
        "expected_held",
        "expected_revision",
        "expected_detail",
    ),
    [
        pytest.param(["tasks"], None, 200, ["tasks"], ["tasks"], 1, "", id="passes"),
        pytest.param(
            ["rainbow"],
            None,
            422,
            None,
            ["decisions"],
            0,
            "config.yaml: display.visible_kinds",
            id="schema_mismatch",
        ),
        pytest.param(
            ["tasks"],
            "https://attacker.example",
            403,
            None,
            ["decisions"],
            0,
            "",
            id="other_origin",
        ),
    ],
)
def test_reload_response(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    visible_kinds: list[str],
    origin: str | None,
    expected_status: int,
    expected_kinds: list[str] | None,
    expected_held: list[str],
    expected_revision: int,
    expected_detail: str,
) -> None:
    """通れば差し替え、通らなければ前の設定のまま違う箇所を返却する（正常系）。"""
    # 準備
    root = make_workspace()
    context = _context(root, {**valid_settings, "display": {"visible_kinds": ["decisions"]}})
    # 手で修正した config.yaml
    write_yaml(
        root / RECORD_DIR / "config.yaml",
        {**valid_settings, "display": {"visible_kinds": visible_kinds}},
    )
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    response = serve.reload_response(context, origin=origin)
    # 検証
    payload = as_dict(cast("object", json.loads(response.body)))
    assert response.status == expected_status
    assert as_dict(as_dict(payload.get("settings", {})).get("display", {})).get("visible_kinds") == expected_kinds
    assert expected_detail in as_str(payload.get("detail", ""))
    assert context.settings.current().get("display", {}).get("visible_kinds") == expected_held
    assert context.settings.revision() == expected_revision
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before


class _FakeTranscriber:
    """presets と transcribe の結果を決め、受けた引数を記録する偽の文字起こし。"""

    def __init__(
        self,
        *,
        presets: list[str] | None = None,
        presets_error: Exception | None = None,
        text: str = "",
        transcribe_error: Exception | None = None,
    ) -> None:
        self._presets = presets or []
        self._presets_error = presets_error
        self._text = text
        self._transcribe_error = transcribe_error
        self.transcribe_calls: list[tuple[bytes, str, str | None]] = []

    def presets(self) -> list[str]:
        """決めた例外があれば送出し、無ければ決めた一覧を返却する。"""
        if self._presets_error is not None:
            raise self._presets_error
        return self._presets

    def transcribe(self, audio: bytes, content_type: str, *, preset: str | None) -> str:
        """受けた引数を記録し、決めた例外があれば送出し、無ければ決めた文字を返却する。"""
        self.transcribe_calls.append((audio, content_type, preset))
        if self._transcribe_error is not None:
            raise self._transcribe_error
        return self._text


def _voice_context(root: Path, fake: _FakeTranscriber | None) -> serve.ServeContext:
    """偽の文字起こしを持つ、待ち受けない配信の文脈を作る。"""
    return serve.ServeContext(
        root=root,
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder({}),
        transcriber=fake,
    )


def _with_transcription(settings: dict[str, object], **transcription: object) -> dict[str, object]:
    """設定に transcription を追加したコピーを返却する。"""
    return {**settings, "transcription": transcription}


def test_transcription_response(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """使用できるときは候補と設定を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings=_with_transcription(valid_settings, preset="開発"))
    fake = _FakeTranscriber(presets=["一般", "開発"])
    registry = serve.PreviewRegistry(threading.Lock(), port=PORT, transcriber=fake)
    url, _started = registry.start(root)
    # 実行
    response = serve.transcription_response(_voice_context(root, fake), origin=None)
    try:
        with _client(registry) as client:
            over_http = client.get(f"{_base_of(url)}/api/transcription")
        cache_control = over_http.headers["Cache-Control"]
    finally:
        registry.stop_all()
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == {
        "available": True,
        "reason": None,
        "detail": None,
        "presets": ["一般", "開発"],
        "preset": "開発",
    }
    assert cache_control == "no-store"


def test_transcription_response_when_unavailable(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """使用できないときも 200 で理由を返却し、設定が無ければ既定（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    fake = _FakeTranscriber(presets_error=TranscriberStoppedError("refused"))
    # 実行
    response = serve.transcription_response(_voice_context(root, fake), origin=None)
    # 検証
    assert response.status == 200
    payload = as_dict(cast("object", json.loads(response.body)))
    assert (payload["available"], payload["reason"], payload["presets"]) == (False, "stopped", [])
    assert "action" not in payload
    assert payload["preset"] is None
    assert b"voice-paste" not in response.body


@pytest.mark.parametrize(
    ("origin", "preset", "status", "detail"),
    [
        pytest.param("https://attacker.example", "開発", 403, "", id="origin"),
        pytest.param(None, 1, 422, "config.yaml: transcription.preset", id="invalid-settings"),
    ],
)
def test_transcription_response_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    origin: str | None,
    preset: object,
    status: int,
    detail: str,
) -> None:
    """送信元の違いと崩れた設定（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings=_with_transcription(valid_settings, preset=preset))
    fake = _FakeTranscriber(presets=["一般"])
    # 実行
    response = serve.transcription_response(_voice_context(root, fake), origin=origin)
    # 検証
    assert response.status == status
    assert detail in as_str(as_dict(cast("object", json.loads(response.body)))["detail"])


def test_transcribe_response(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """音声とプリセットを引き渡して作成した文字を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings=_with_transcription(valid_settings, preset="開発"))
    fake = _FakeTranscriber(text="案 A にする")
    records = root / RECORD_DIR
    mtimes_before = {path.name: path.stat().st_mtime_ns for path in records.iterdir() if path.is_file()}
    # 実行
    response = serve.transcribe_response(
        _voice_context(root, fake),
        content_type="audio/webm;codecs=opus",
        origin=None,
        body=b"abc",
    )
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == {"text": "案 A にする"}
    assert fake.transcribe_calls == [(b"abc", "audio/webm;codecs=opus", "開発")]
    mtimes_after = {path.name: path.stat().st_mtime_ns for path in records.iterdir() if path.is_file()}
    assert mtimes_after == mtimes_before


def test_transcribe_response_when_no_preset(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """プリセットが無ければ None を引き渡す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    fake = _FakeTranscriber(text="x")
    # 実行
    serve.transcribe_response(
        _voice_context(root, fake), content_type="audio/webm", origin=None, body=b"abc"
    )
    # 検証
    assert fake.transcribe_calls == [(b"abc", "audio/webm", None)]


@pytest.mark.parametrize(
    ("fake", "status", "reason"),
    [
        pytest.param(
            _FakeTranscriber(transcribe_error=TranscriberStoppedError("refused")), 503, "stopped", id="stopped"
        ),
        pytest.param(
            _FakeTranscriber(transcribe_error=TranscriberUnsupportedError("404")),
            503,
            "unsupported",
            id="unsupported",
        ),
        pytest.param(
            _FakeTranscriber(transcribe_error=TranscriptionFailedError("busy")), 502, None, id="failed"
        ),
        pytest.param(
            _FakeTranscriber(transcribe_error=TranscriptionTimeoutError("stalled")), 504, None, id="timeout"
        ),
        pytest.param(None, 503, "stopped", id="none"),
    ],
)
def test_transcribe_response_when_transcriber_failed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    fake: _FakeTranscriber | None,
    status: int,
    reason: str | None,
) -> None:
    """文字起こしの失敗の種類をステータスに分ける（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    response = serve.transcribe_response(
        _voice_context(root, fake), content_type="audio/webm", origin=None, body=b"abc"
    )
    # 検証
    payload = as_dict(cast("object", json.loads(response.body)))
    assert response.status == status
    assert payload.get("reason") == reason
    assert "busy" not in as_str(payload["detail"])


@pytest.mark.parametrize(
    ("content_type", "origin", "body", "status"),
    [
        pytest.param("application/json", None, b"abc", 415, id="content-type"),
        pytest.param("audio/webm", "https://attacker.example", b"abc", 403, id="origin"),
        pytest.param("audio/webm", None, b"", 400, id="empty"),
    ],
)
def test_transcribe_response_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    content_type: str,
    origin: str | None,
    body: bytes,
    status: int,
) -> None:
    """構造の違う要求は文字起こしへ引き渡さない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    fake = _FakeTranscriber(text="x")
    # 実行
    response = serve.transcribe_response(
        _voice_context(root, fake), content_type=content_type, origin=origin, body=body
    )
    # 検証
    assert response.status == status
    assert fake.transcribe_calls == []


def test_send_file(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """ファイルの全体と範囲を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    data = bytes(range(250)) * 4
    files = root / "files"
    files.mkdir()
    (files / "clip.mp4").write_bytes(data)
    url, _started = registry.start(root)
    # 実行
    with _client(registry) as client:
        whole = client.get(f"{_base_of(url)}/files/clip.mp4")
        part = client.get(f"{_base_of(url)}/files/clip.mp4", headers={"Range": "bytes=100-199"})
    # 検証
    assert whole.status_code == 200
    assert whole.content == data
    assert whole.headers["Content-Type"] == "video/mp4"
    assert whole.headers["Cache-Control"] == "no-cache"
    assert whole.headers["Content-Security-Policy"] == "sandbox"
    assert part.status_code == 206
    assert part.content == data[100:200]
    assert part.headers["Content-Range"] == "bytes 100-199/1000"
    assert part.headers["Cache-Control"] == "no-cache"
    assert part.headers["Content-Security-Policy"] == "sandbox"
    for response in (whole, part):
        assert response.headers["ETag"].startswith('"')
        assert "GMT" in response.headers["Last-Modified"]


def test_send_file_when_conditional(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """検証の値とバージョンを要求から取り出して応答する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    files = root / "files"
    files.mkdir()
    (files / "clip.mp4").write_bytes(b"\x00" * 1000)
    url, _started = registry.start(root)
    # 実行
    with _client(registry) as client:
        head = client.head(f"{_base_of(url)}/files/clip.mp4")
        etag = head.headers["ETag"]
        not_modified = client.get(f"{_base_of(url)}/files/clip.mp4", headers={"If-None-Match": etag})
        versioned = client.get(f"{_base_of(url)}/files/clip.mp4", params={"v": etag})
    # 検証
    assert head.status_code == 200
    assert head.content == b""
    assert head.headers["Content-Length"] == "1000"
    assert not_modified.status_code == 304
    assert not_modified.content == b""
    assert versioned.status_code == 200
    assert versioned.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_send_file_when_large(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """書き出しの単位より大きいファイルは、最初の片を返却した時点で残りを読み込んでいない（正常系）。"""
    # 準備（書き出しの単位を小さくし、最初の片を受けた後にファイルの後ろを書き換える）
    monkeypatch.setattr(serve, "FILE_WRITE_CHUNK", 4)
    root = make_workspace(make_item("D-1"))
    files = root / "files"
    files.mkdir()
    path = files / "clip.mp4"
    path.write_bytes(b"aaaabbbbcccc")
    plan = serve.plan_file(path, files_serve.FileRequest())
    # 実行
    chunks = serve._file_chunks(plan)
    first = next(chunks)
    path.write_bytes(b"aaaaXXXXYYYY")
    rest = list(chunks)
    # 検証（後ろの片は、最初の片を返却した後の中身）
    assert first == b"aaaa"
    assert rest == [b"XXXX", b"YYYY"]


def test_send_file_when_missing(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """解決できなければ 404 で、外部のファイルの中身を返却しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / "files").mkdir()
    config = (root / RECORD_DIR / "config.yaml").read_bytes()
    url, _started = registry.start(root)
    # 実行（.. を正規化させずに送信する）
    with _client(registry) as client:
        missing = client.get(f"{_base_of(url)}/files/missing.mp4")
        outside = client.get(f"{_base_of(url)}/files/%2E%2E/.mindstella/config.yaml")
    # 検証
    assert missing.status_code == 404
    assert missing.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert missing.headers["Content-Security-Policy"] == "sandbox"
    assert missing.headers["X-Content-Type-Options"] == "nosniff"
    assert outside.status_code == 404
    assert outside.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert config not in outside.content


def test_send_text(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """docs/・files/ のテキストの本文を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    overview = '# 概要\n\n<!-- include: {"path": "../../files/prompt.txt"} -->\n'
    prompt = "1 行目\n2 行目\n"
    (root / "docs" / "parts").mkdir(parents=True)
    (root / "docs" / "parts" / "overview.mark.md").write_text(overview, encoding="utf-8")
    (root / "files").mkdir()
    (root / "files" / "prompt.txt").write_text(prompt, encoding="utf-8")
    url, _started = registry.start(root)
    # 実行
    with _client(registry) as client:
        doc = client.get(f"{_base_of(url)}/text/docs/parts/overview.mark.md")
        text = client.get(f"{_base_of(url)}/text/files/prompt.txt")
    # 検証
    assert doc.status_code == 200
    assert doc.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert doc.headers["Cache-Control"] == "no-cache"
    assert doc.headers["Content-Security-Policy"] == "sandbox"
    assert doc.text == overview
    assert text.status_code == 200
    assert text.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert text.headers["Cache-Control"] == "no-cache"
    assert text.headers["Content-Security-Policy"] == "sandbox"
    assert text.text == prompt


def test_send_text_when_not_found(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """範囲の外・無い・テキストでないファイルは 404（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    (root / "files").mkdir()
    (root / "files" / "shot.png").write_bytes(png)
    config = (root / RECORD_DIR / "config.yaml").read_bytes()
    url, _started = registry.start(root)
    # 実行
    with _client(registry) as client:
        outside = client.get(f"{_base_of(url)}/text/.mindstella/config.yaml")
        missing = client.get(f"{_base_of(url)}/text/docs/missing.md")
        not_text = client.get(f"{_base_of(url)}/text/files/shot.png")
    # 検証
    assert outside.status_code == 404
    assert outside.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert outside.headers["Content-Security-Policy"] == "sandbox"
    assert config not in outside.content
    assert missing.status_code == 404
    assert missing.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert missing.headers["Content-Security-Policy"] == "sandbox"
    assert not_text.status_code == 404
    assert not_text.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert not_text.headers["Content-Security-Policy"] == "sandbox"
    assert png not in not_text.content
    assert not_text.json()["type"] != missing.json()["type"]


def test_send_text_when_too_large(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """大きすぎるファイルは 413（正常系）。"""
    # 準備
    monkeypatch.setattr("mindstella.shared.text_serve.TEXT_MAX_BYTES", 8)
    root = make_workspace(make_item("D-1"))
    (root / "files").mkdir()
    (root / "files" / "large.txt").write_bytes(b"secret!!!")
    url, _started = registry.start(root)
    # 実行
    with _client(registry) as client:
        response = client.get(f"{_base_of(url)}/text/files/large.txt")
    # 検証
    assert response.status_code == 413
    assert response.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert b"secret!!!" not in response.content


def test_endpoint(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """/w/{ID} の下で画面と記録を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="配った問い"))
    url, _started = registry.start(root)
    # 実行
    with _client(registry) as client:
        page = client.get(_path_of(url))
        records = client.get(f"{_base_of(url)}/api/records")
    # 検証
    assert page.status_code == 200
    assert page.headers["Cache-Control"] == "no-store"
    assert "text/html" in page.headers["Content-Type"]
    assert records.status_code == 200
    assert records.headers["Cache-Control"] == "no-cache"
    assert "配った問い" in records.text


@pytest.mark.parametrize("name", [pytest.param("notes", id="ascii"), pytest.param("家計簿", id="japanese")])
def test_endpoint_when_redirect(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    name: str,
) -> None:
    """ワークスペースの先頭と前の画面の URL を、search を残してリダイレクトする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name=name)
    url, _started = registry.start(root)
    base = _base_of(url)
    # 実行
    with _client(registry) as client:
        bare = client.get(base, follow_redirects=False)
        old_page = client.get(f"{base}/mindstella.html", follow_redirects=False)
        old_spa = client.get(f"{base}/spa/?tab=decisions&id=D-1", follow_redirects=False)
    # 検証
    assert (bare.status_code, bare.headers["Location"]) == (302, f"{base}/")
    assert (old_page.status_code, old_page.headers["Location"]) == (302, f"{base}/")
    assert (old_spa.status_code, old_spa.headers["Location"]) == (302, f"{base}/?tab=decisions&id=D-1")


def test_endpoint_when_workspace_not_served(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配っていない ID は 404 で、ほかのワークスペースの記録を返却しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="配った問い"))
    registry.start(root)
    # 実行
    with _client(registry) as client:
        response = client.get(f"{serve.PREVIEW_PREFIX}/mindstella-x-000000/api/records")
    # 検証
    assert response.status_code == 404
    assert response.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert "配った問い" not in response.text


def test_endpoint_when_host_mismatch(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """Host が合わなければ 403 で、画面を返却しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)
    # 実行
    with _client(registry) as client:
        response = client.get(_path_of(url), headers={"Host": f"attacker.example:{PORT}"})
    # 検証
    assert response.status_code == 403
    assert "<html" not in response.text.lower()


def test_endpoint_when_two_workspaces(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """溜めたコメントは送信したワークスペースだけに入る（正常系）。"""
    # 準備
    first = make_workspace(make_item("D-1"), name="first")
    second = make_workspace(make_item("D-1"), name="second")
    url1, _started1 = registry.start(first)
    url2, _started2 = registry.start(second)
    body = _post_body(target="D-1", body="A へのコメント")
    # 実行
    with _client(registry) as client:
        posted = client.post(
            f"{_base_of(url1)}/api/comments",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        first_comments = cast("object", client.get(f"{_base_of(url1)}/api/comments").json())
        second_comments = cast("object", client.get(f"{_base_of(url2)}/api/comments").json())
    # 検証
    assert posted.status_code == 201
    assert "A へのコメント" in json.dumps(first_comments, ensure_ascii=False)
    assert "A へのコメント" not in json.dumps(second_comments, ensure_ascii=False)


class _RecordingTargets(InputTargets):
    """enter_or_restart の引数を記録し、入力しなかったことにする宛先の台帳。"""

    def __init__(self) -> None:
        """記録を空にする。"""
        super().__init__()
        self.calls: list[tuple[int, int]] = []

    @override
    def enter_or_restart(self, root: Path, count: int, *, choices: int = 0) -> tuple[bool, bool]:
        """届いた件数と案の選択の件数を記録し、入力していないことを返却する。"""
        self.calls.append((count, choices))
        return False, False


def test_endpoint_when_choices_sent(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """案の選択をまとめて送信すると、検討事項の ID つきで返却し、入力に案の選択の件数を引き渡す（正常系）。"""
    # 準備
    targets = _RecordingTargets()
    registry = serve.PreviewRegistry(threading.Lock(), port=PORT, input_targets=targets)
    root = make_workspace(
        make_item("D-1", options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]),
        make_item("D-2"),
    )
    url, _started = registry.start(root)
    base = _base_of(url)
    headers = {"Content-Type": "application/json"}
    # 実行
    try:
        with _client(registry) as client:
            choice = client.post(
                f"{base}/api/comments",
                content=json.dumps({"target": "D-1", "choice": {"key": "B"}}),
                headers=headers,
            )
            comment = client.post(
                f"{base}/api/comments", content=_post_body(target="D-2", body="D-2 への意見"), headers=headers
            )
            ids = [choice.json()["id"], comment.json()["id"]]
            sent = client.post(
                f"{base}/api/comments/send", content=json.dumps({"ids": ids}), headers=headers
            )
    finally:
        registry.stop_all()
    # 検証
    assert sent.status_code == 201
    rows = {row["comment"]: row for row in as_dicts(as_dict(cast("object", sent.json()))["items"])}
    assert (rows[ids[0]]["decision"], rows[ids[0]]["thread"]) == ("D-1", None)
    assert targets.calls == [(1, 1)]


@contextlib.contextmanager
def _live_server(registry: serve.PreviewRegistry) -> Generator[str]:
    """経路を登録したアプリを 127.0.0.1 の空きポートで本当に待ち受け、その基底 URL を返却する（閉じると止める）。

    TestClient はアプリが応答を終えるまで本文を集めるため、終わらない Server-Sent Events は本物の待ち受けで受け取る。
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = cast("tuple[str, int]", sock.getsockname())[1]
    server = uvicorn.Server(uvicorn.Config(_preview_app(registry), log_level="warning", lifespan="off"))
    runner = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    runner.start()
    deadline = time.monotonic() + HTTP_TIMEOUT_SEC
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        runner.join(timeout=HTTP_TIMEOUT_SEC)
        sock.close()


def test_stream(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """書き換えると changed を送信し、閉じたら通知のスレッドが終わる（正常系）。"""
    # 準備
    monkeypatch.setattr(serve, "POLL_INTERVAL_SEC", 0.05)
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)
    before = set(threading.enumerate())
    received = ""
    # 実行（受け取れないときは読み取りの上限秒数で fail して終わる）
    with (
        _live_server(registry) as base,
        httpx.Client(timeout=HTTP_TIMEOUT_SEC) as client,
        client.stream(
            "GET", f"{base}{_base_of(url)}/api/events", headers={"Host": f"127.0.0.1:{PORT}"}
        ) as stream,
    ):
        assert stream.status_code == 200
        ai_update(root, "D-1", {"title": "書き換えた問い"})
        for chunk in stream.iter_text():
            received += chunk
            if "changed" in received:
                break
    # 検証（閉じた後、通知のために追加したスレッドと待ち受けが上限秒数のうちに全て終わる）
    deadline = time.monotonic() + HTTP_TIMEOUT_SEC
    added = set(threading.enumerate()) - before
    while added and time.monotonic() < deadline:
        time.sleep(0.05)
        added = set(threading.enumerate()) - before
    assert "changed" in received
    assert added == set()


def _delay_first_call[**P, T](func: Callable[P, T]) -> Callable[P, T]:
    """1 回目の呼び出しだけ、待ってから func を呼ぶ関数を作る。"""
    delays = iter([BASELINE_DELAY_SEC])

    def _call(*args: P.args, **kwargs: P.kwargs) -> T:
        """1 回目なら待ち、func の戻り値を返却する。"""
        time.sleep(next(delays, 0))
        return func(*args, **kwargs)

    return _call


def _slow_workspace_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    """書き換えのマーカーの 1 回目の読み込みを遅らせる。"""
    monkeypatch.setattr(serve, "workspace_signature", _delay_first_call(serve.workspace_signature))


def _slow_session_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    """セッションの状態のマーカーの 1 回目の読み込みを遅らせる。"""
    make_signature = serve._session_signature

    def _make(context: serve.ServeContext) -> Callable[[], str]:
        """元の関数が作るマーカーの関数を、1 回目だけ遅らせる。"""
        signature = make_signature(context)
        assert signature is not None
        return _delay_first_call(signature)

    monkeypatch.setattr(serve, "_session_signature", _make)


def _rewrite_record(root: Path, _state_root: Path) -> None:
    """検討事項 D-1 を書き換える。"""
    ai_update(root, "D-1", {"title": "書き換えた問い"})


def _rewrite_session(root: Path, state_root: Path) -> None:
    """MindStella のセッションの状態のファイルを書き込む。"""
    session = state.SessionState(session="s-1", status="restarting", started_at=FIRST_OPENED)
    state.update_session(state_root, workspace_id_of(root), lambda _current: session)


def _receive_until(stream: httpx.Response, word: str) -> str:
    """word が届くまで受け取った本文を返却する（届かなければ読み取りの上限秒数で httpx.ReadTimeout になる）。"""
    received = ""
    for chunk in stream.iter_text():
        received += chunk
        if word in received:
            break
    return received


@pytest.mark.parametrize(
    ("slow_down", "rewrite", "event"),
    [
        pytest.param(_slow_workspace_signature, _rewrite_record, "event: changed", id="record"),
        pytest.param(_slow_session_signature, _rewrite_session, "event: session", id="session"),
    ],
)
def test_stream_when_baseline_slow(
    detected_registry: serve.PreviewRegistry,
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    slow_down: Callable[[pytest.MonkeyPatch], None],
    rewrite: Callable[[Path, Path], None],
    event: str,
) -> None:
    """起点の読み込みが遅れても、応答を受け取った直後の書き換えを通知する（正常系）。"""
    # 準備
    monkeypatch.setattr(serve, "POLL_INTERVAL_SEC", 0.05)
    root = make_workspace(make_item("D-1"))
    url, _started = detected_registry.start(root)
    slow_down(monkeypatch)
    # 実行
    with (
        _live_server(detected_registry) as base,
        httpx.Client(timeout=HTTP_TIMEOUT_SEC) as client,
        client.stream(
            "GET", f"{base}{_base_of(url)}/api/events", headers={"Host": f"127.0.0.1:{PORT}"}
        ) as stream,
    ):
        rewrite(root, tmp_path / "state")
        received = _receive_until(stream, event)
    # 検証
    assert event in received


def _create_response(folder: Path) -> None:
    """応答の記録を作る。"""
    (folder / "response.json").write_text("{}", encoding="utf-8")


def _delete_response(folder: Path) -> None:
    """応答の記録を削除する。"""
    (folder / "response.json").unlink()


def _rewrite_input_watch(folder: Path) -> None:
    """入力の状況を書き換える。"""
    (folder / "input-watch.json").write_text('{"notifications": []}', encoding="utf-8")


@pytest.mark.parametrize(
    ("existing", "rewrite"),
    [
        pytest.param([], _create_response, id="response_created"),
        pytest.param(["response.json"], _delete_response, id="response_deleted"),
        pytest.param(["input-watch.json"], _rewrite_input_watch, id="input_watch"),
    ],
)
def test_stream_when_response_changed(
    detected_registry: serve.PreviewRegistry,
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    existing: list[str],
    rewrite: Callable[[Path], None],
) -> None:
    """応答の記録と入力の状況の書き換えも、セッションの状態の変化として通知する（正常系）。"""
    # 準備
    monkeypatch.setattr(serve, "POLL_INTERVAL_SEC", 0.05)
    # 通知が届かない場合に、つなぎ続けるための行で読み取りの上限が延びないようにする
    monkeypatch.setattr(serve, "KEEPALIVE_SEC", 600.0)
    root = make_workspace(make_item("D-1"))
    url, _started = detected_registry.start(root)
    folder = state.workspace_dir(tmp_path / "state", workspace_id_of(root))
    _rewrite_session(root, tmp_path / "state")
    for name in existing:
        (folder / name).write_text("{}", encoding="utf-8")
    # 実行
    with (
        _live_server(detected_registry) as base,
        httpx.Client(timeout=HTTP_TIMEOUT_SEC) as client,
        client.stream(
            "GET", f"{base}{_base_of(url)}/api/events", headers={"Host": f"127.0.0.1:{PORT}"}
        ) as stream,
    ):
        rewrite(folder)
        received = _receive_until(stream, "event: session")
    # 検証
    assert "event: session" in received


def _rewrite_ancestor_claude_md(root: Path, _state_root: Path) -> None:
    """上のフォルダの CLAUDE.md を書き換える。"""
    (root.parent / "CLAUDE.md").write_text("書き換えた本文\n", encoding="utf-8")


def _switch_config_dir(root: Path, state_root: Path) -> None:
    """セッションの設定のフォルダを変える。"""
    session = state.SessionState(
        session="s-1", status="running", started_at=FIRST_OPENED, claude_config_dir=str(root.parent / "claude-2")
    )
    state.update_session(state_root, workspace_id_of(root), lambda _current: session)


@pytest.mark.usefixtures("claude_home")
@pytest.mark.parametrize(
    "change",
    [pytest.param(_rewrite_ancestor_claude_md, id="ancestor"), pytest.param(_switch_config_dir, id="config_dir")],
)
def test_stream_when_claude_md_changed(
    detected_registry: serve.PreviewRegistry,
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[Path, Path], None],
) -> None:
    """適用されている CLAUDE.md の書き換えを通知する（正常系）。"""
    # 準備
    monkeypatch.setattr(serve, "POLL_INTERVAL_SEC", 0.05)
    root = make_workspace()
    (root.parent / "CLAUDE.md").write_text(RULE_R1, encoding="utf-8")
    url, _started = detected_registry.start(root)
    # 実行（受け取れないときは読み取りの上限秒数で fail して終わる）
    with (
        _live_server(detected_registry) as base,
        httpx.Client(timeout=HTTP_TIMEOUT_SEC) as client,
        client.stream(
            "GET", f"{base}{_base_of(url)}/api/events", headers={"Host": f"127.0.0.1:{PORT}"}
        ) as stream,
    ):
        change(root, tmp_path / "state")
        received = _receive_until(stream, "event: changed")
    # 検証
    assert "event: changed" in received


# 本文の上限（128 KiB）を超える CLAUDE.md の編集
LARGE_EDIT = json.dumps({"op": "set", "target": "local-rule", "key": "body", "value": "x" * (128 * 1024 + 1)}).encode()


@pytest.mark.usefixtures("claude_home")
@pytest.mark.parametrize(
    ("path", "content_type", "expected", "received"),
    [
        pytest.param("/api/edits", "application/json", 201, True, id="edit"),
        pytest.param("/api/comments", "application/json", 400, False, id="comment"),
        pytest.param("/api/edits", "text/plain", 415, False, id="edit_not_json"),
    ],
)
def test_write_when_edit_large(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    content_type: str,
    expected: int,
    *,
    received: bool,
) -> None:
    """編集のみ本文の大きさの上限を設けず、受け付けない要求の本文は受信しない（正常系）。"""
    # 準備
    root = make_workspace()
    url, _started = registry.start(root)
    bodies: list[int] = []
    read_body = Request.body

    async def _body(self: Request) -> bytes:
        """受信した本文の大きさを記録する。"""
        data = await read_body(self)
        bodies.append(len(data))
        return data

    monkeypatch.setattr(Request, "body", _body)
    # 実行
    with _client(registry) as client:
        response = client.post(f"{_base_of(url)}{path}", content=LARGE_EDIT, headers={"Content-Type": content_type})
    # 検証
    assert response.status_code == expected
    assert bodies == ([len(LARGE_EDIT)] if received else [])


def test_stream_when_baseline_pending(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """起点の読み込みの間も、ほかの要求に応答する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)
    headers = {"Host": f"127.0.0.1:{PORT}"}
    reading = threading.Event()
    release = threading.Event()
    read_signature = serve.workspace_signature

    def _wait_signature(target: Path) -> str:
        """読み込み始めたことを知らせ、合図まで（上限秒数まで）待ってから元の関数を呼ぶ。"""
        reading.set()
        release.wait(HTTP_TIMEOUT_SEC)
        return read_signature(target)

    monkeypatch.setattr(serve, "workspace_signature", _wait_signature)

    def _open_events(base: str) -> int:
        """書き換えの通知につなぎ、応答のステータスコードを返却する。"""
        with httpx.stream(
            "GET", f"{base}{_base_of(url)}/api/events", headers=headers, timeout=HTTP_TIMEOUT_SEC
        ) as stream:
            return stream.status_code

    # 実行
    with _live_server(registry) as base, ThreadPoolExecutor(max_workers=1) as executor:
        events = executor.submit(_open_events, base)
        started = reading.wait(HTTP_TIMEOUT_SEC)
        comments = httpx.get(
            f"{base}{_base_of(url)}/api/comments", headers=headers, timeout=HTTP_TIMEOUT_SEC
        )
        answered_early = events.done()
        release.set()
        events_status = events.result(timeout=HTTP_TIMEOUT_SEC)
    # 検証
    assert started is True
    assert comments.status_code == 200
    assert answered_early is False
    assert events_status == 200


def test_stream_when_baseline_unreadable(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """起点を読み込めなければ 500 を返却し、通知を開始しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)

    def _unreadable(_root: Path) -> str:
        """ファイルを読み込めない例外を送出する。"""
        msg = "読み込めない"
        raise OSError(msg)

    monkeypatch.setattr(serve, "workspace_signature", _unreadable)
    # 実行
    with _live_server(registry) as base:
        response = httpx.get(
            f"{base}{_base_of(url)}/api/events",
            headers={"Host": f"127.0.0.1:{PORT}"},
            timeout=HTTP_TIMEOUT_SEC,
        )
        threads = [thread.name for thread in threading.enumerate()]
    # 検証
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json; charset=utf-8"
    assert "読み込めない" in response.json()["detail"]
    assert f"mindstella-events-{workspace_id_of(root)}" not in threads
    failed = [record for record in caplog.records if record.msg.startswith("mindstella.serve.events_baseline_failed")]
    assert [record.levelname for record in failed] == ["ERROR"]


def _time_to_compare(context: serve.ServeContext) -> float:
    """組み立ての始まりを待つ比較に入るまでの秒数を返却する。"""
    started_at = time.monotonic()
    with context.records_cache.gate.comparing(wait_build=True):
        return time.monotonic() - started_at


def test_stream_counts_connection(
    registry: serve.PreviewRegistry,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通知の接続がある間のみ、変更の検知が組み立ての始まりを待つ（正常系）。"""
    # 準備
    monkeypatch.setattr(serve, "POLL_INTERVAL_SEC", 0.05)
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)
    context = registry.context_of(workspace_id_of(root))
    assert context is not None
    monkeypatch.setattr(context.records_cache, "gate", BuildGate(wait_sec=0.2))
    watcher_name = f"mindstella-events-{workspace_id_of(root)}"
    # 実行
    with _live_server(registry) as base, httpx.Client(timeout=HTTP_TIMEOUT_SEC) as client:
        with client.stream(
            "GET", f"{base}{_base_of(url)}/api/events", headers={"Host": f"127.0.0.1:{PORT}"}
        ) as stream:
            assert stream.status_code == 200
            opened = _time_to_compare(context)
        deadline = time.monotonic() + HTTP_TIMEOUT_SEC
        while time.monotonic() < deadline and watcher_name in [thread.name for thread in threading.enumerate()]:
            time.sleep(0.05)
        closed = _time_to_compare(context)
    # 検証
    assert opened >= 0.2
    assert closed < 0.2


def test_transcribe_when_too_large(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """Content-Length の無い上限超えの音声は 413 で、文字起こしを呼ばない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    fake = _FakeTranscriber(presets=[])
    registry = serve.PreviewRegistry(threading.Lock(), port=PORT, transcriber=fake)
    url, _started = registry.start(root)

    def _chunks() -> Iterator[bytes]:
        """長さを明かさずに、上限を 1 バイト超える音声を分けて引き渡す。"""
        remaining = serve.MAX_AUDIO_BYTES + 1
        while remaining > 0:
            size = min(remaining, 1 << 20)
            remaining -= size
            yield b"\0" * size

    # 実行
    try:
        with _client(registry) as client:
            response = client.post(
                f"{_base_of(url)}/api/transcriptions",
                content=_chunks(),
                headers={"Content-Type": "audio/webm"},
            )
    finally:
        registry.stop_all()
    # 検証
    assert response.status_code == 413
    assert fake.transcribe_calls == []


def test_load_external_access_with_public_host() -> None:
    """公開 URL のホスト名を許可するホスト名に加える（正常系）。"""
    # 実行
    with_env = serve.load_external_access(
        {"MINDSTELLA_ALLOWED_HOSTS": "a.example"}, public_host="preview.example.test"
    )
    without_env = serve.load_external_access({}, public_host="preview.example.test")
    # 検証
    assert with_env.allowed_hosts == frozenset({"a.example", "preview.example.test"})
    assert without_env.allowed_hosts == frozenset({"preview.example.test"})


def test_stream_events_when_session_changed(tmp_path: Path) -> None:
    """セッションの状態のマーカーが変わったら session を書き込む（正常系）。"""
    # 準備
    written: list[bytes] = []
    write = _recording_write(written, fail_on_call=2, error=BrokenPipeError)
    session_marks = iter(["s1", "s2", "s2", "s3"])
    # 実行
    serve.stream_events(
        tmp_path,
        write,
        serve.EventBaseline(signature="a", session="s1"),
        sleep=lambda seconds: None,
        clock=_SteppingClock(0.25),
        signature=lambda root: "a",
        session_signature=lambda: next(session_marks),
    )
    # 検証
    assert written == [b"event: session\ndata: {}\n\n"]


def test_stream_events_when_duplicates_detected(tmp_path: Path) -> None:
    """重なった ID を求めた後に 1 回、以後は集まりが変わった場合に duplicate_ids を記載する（正常系）。"""
    # 準備
    written: list[bytes] = []
    write = _recording_write(written, fail_on_call=3, error=BrokenPipeError)
    found: Iterator[tuple[str, ...] | None] = iter([None, (), (), ("D-1",), ("D-1",), ()])
    # 実行
    serve.stream_events(
        tmp_path,
        write,
        serve.EventBaseline(signature="a", session=None),
        sleep=lambda seconds: None,
        clock=_SteppingClock(0.25),
        signature=lambda root: "a",
        duplicates=lambda root: next(found),
    )
    # 検証
    assert written == [b"event: duplicate_ids\ndata: []\n\n", b'event: duplicate_ids\ndata: ["D-1"]\n\n']
    assert list(found) == []


def _session_context(root: Path, access: serve.SessionAccess | None) -> serve.ServeContext:
    """画面からのセッションの操作を持つ配信の文脈を作る。"""
    return serve.ServeContext(
        root=root,
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder({}),
        workspace_id="W-1",
        sessions=access,
    )


def _accepting_restart(*_args: object) -> tuple[int, dict[str, object]]:
    """再起動を受け付ける。"""
    return 202, {}


def _refusing_restart(*_args: object) -> tuple[int, dict[str, object]]:
    """再起動の途中として断る。"""
    raise errors.ApiError(409, "restarting", "MindStella のセッションは restarting の途中です")


def _session_access(
    status: Callable[[str, Path], dict[str, object]] | None,
) -> serve.SessionAccess | None:
    """状態の操作を持つ画面からのセッションの操作を作る。status が None なら操作も None。"""
    # 状態の操作が無い場合は、画面からのセッションの操作を持たない配信にする
    if status is None:
        return None
    return serve.SessionAccess(
        status=status,
        restart=lambda workspace_id, account, resume: (202, {}),
        reopen=lambda workspace_id: {},
    )


# 操作が返却するセッションの状態（落ちて再起動に失敗した）
CRASHED_STATUS: dict[str, object] = {"status": "crashed", "last_error": "x", "waiting": 2, "warnings": []}


def _crashed_status(workspace_id: str, folder: Path) -> dict[str, object]:
    """落ちて再起動に失敗したセッションの状態を返却する。"""
    return CRASHED_STATUS


@pytest.mark.parametrize(
    ("status", "expected_body"),
    [
        pytest.param(_crashed_status, CRASHED_STATUS, id="access"),
        pytest.param(
            None,
            {
                "status": "none",
                "last_error": None,
                "waiting": 0,
                "warnings": [],
                "account": None,
                "specified_account": None,
                "closed": False,
                "background_tasks": [],
                "session_crons": [],
                "unidentified": False,
                "activity": "stopped",
                "balancer_account": None,
                "context": None,
                "model": None,
                "current_work": None,
                "tmux": None,
            },
            id="no_access",
        ),
    ],
)
def test_session_response(
    tmp_path: Path,
    status: Callable[[str, Path], dict[str, object]] | None,
    expected_body: dict[str, object],
) -> None:
    """操作の応答をそのまま返し、操作が無ければ none（正常系）。"""
    # 準備
    context = _session_context(tmp_path, _session_access(status))
    # 実行
    response = serve.session_response(context)
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == expected_body


def test_session_response_when_called(tmp_path: Path) -> None:
    """操作へ、ワークスペースの ID とフォルダを指定する（正常系）。"""
    # 準備
    calls: list[tuple[str, Path]] = []

    def _status(workspace_id: str, folder: Path) -> dict[str, object]:
        """呼ばれた引数を記録する。"""
        calls.append((workspace_id, folder))
        return {}

    context = _session_context(tmp_path, _session_access(_status))
    # 実行
    serve.session_response(context)
    # 検証
    assert calls == [(context.workspace_id, context.root)]


def _usage_access(usage: Callable[[str], dict[str, object]] | None) -> serve.SessionAccess:
    """利用枠の操作を決めた、画面からのセッションの操作を作る。"""
    return serve.SessionAccess(
        status=lambda workspace_id, folder: {},
        restart=lambda workspace_id, account, resume: (202, {}),
        reopen=lambda workspace_id: {},
        usage=usage,
    )


# 操作が返却する利用枠と、値の無い利用枠
USAGE: dict[str, object] = {
    "five_hour": {"used_percentage": 24.0, "resets_at": None},
    "seven_day": None,
}
NO_USAGE: dict[str, object] = {"five_hour": None, "seven_day": None}


@pytest.mark.parametrize(
    ("access", "expected"),
    [
        pytest.param(_usage_access(lambda workspace_id: USAGE), USAGE, id="access"),
        pytest.param(_usage_access(None), NO_USAGE, id="no_usage"),
        pytest.param(None, NO_USAGE, id="no_access"),
    ],
)
def test_session_usage_response(
    tmp_path: Path, access: serve.SessionAccess | None, expected: dict[str, object]
) -> None:
    """操作の応答をそのまま返却し、操作が無ければ、どちらも null（正常系）。"""
    # 実行
    response = serve.session_usage_response(_session_context(tmp_path, access))
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == expected


def _failing_usage(workspace_id: str) -> dict[str, object]:
    """claude-balancer から取得できない。"""
    raise errors.ApiError(502, "balancer", "接続できません")


def test_session_usage_response_when_unavailable(tmp_path: Path) -> None:
    """取得できなければ、理由を持つ 502 を返却する（異常系）。"""
    # 実行
    response = serve.session_usage_response(
        _session_context(tmp_path, _usage_access(_failing_usage))
    )
    # 検証
    assert response.status == 502
    assert as_dict(cast("object", json.loads(response.body)))["detail"] == "接続できません"


@pytest.mark.parametrize(
    ("marks", "changed"),
    [pytest.param(["a", "b"], True, id="changed"), pytest.param(["a", "a"], False, id="same")],
)
def test_session_signature_when_mark(tmp_path: Path, marks: list[str], *, changed: bool) -> None:
    """ファイルが変わらなくても、操作のマーカーが変われば変わる（正常系）。"""
    # 準備
    left = iter(marks)
    access = serve.SessionAccess(
        status=lambda workspace_id, folder: {},
        restart=lambda workspace_id, account, resume: (202, {}),
        reopen=lambda workspace_id: {},
        mark=lambda current, folder: next(left),
    )
    context = serve.ServeContext(
        root=tmp_path / "ws",
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder({}),
        workspace_id="W-1",
        sessions=access,
        state_root=tmp_path / "state",
    )
    signature = serve._session_signature(context)
    assert signature is not None
    # 実行
    before, after = signature(), signature()
    # 検証
    assert (before != after) is changed


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param('{"session": "S-1", "future_key": 1}', id="unknown_key"),
        pytest.param('{"session": ', id="invalid_json"),
        pytest.param("[]", id="not_object"),
        pytest.param("{}", id="missing_key"),
    ],
)
def test_session_signature_when_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    """セッションの記録を読み込めなくても、前回の記録で続け、警告は変わった場合のみ記録する（異常系）。"""
    # 準備
    root = tmp_path / "state"
    session = state.SessionState(session="S-1", status="running", started_at="2026-12-31T05:00:00+00:00")
    state.update_session(root, "W-1", lambda _current: session)
    seen: list[state.SessionState | None] = []

    def _mark(current: state.SessionState | None, _folder: Path) -> str:
        """指定された記録を控える。"""
        seen.append(current)
        return "mark"

    access = serve.SessionAccess(
        status=lambda workspace_id, folder: {},
        restart=lambda workspace_id, account, resume: (202, {}),
        reopen=lambda workspace_id: {},
        mark=_mark,
    )
    context = serve.ServeContext(
        root=tmp_path / "ws",
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder({}),
        workspace_id="W-1",
        sessions=access,
        state_root=root,
    )
    signature = serve._session_signature(context)
    assert signature is not None
    before = signature()
    (state.workspace_dir(root, "W-1") / state.SESSION_FILE).write_text(broken, encoding="utf-8")
    # 実行
    after, again = signature(), signature()
    # 検証
    assert before != after
    assert after == again
    assert seen == [session, session, session]
    warnings = [record for record in caplog.records if "session_unreadable" in record.getMessage()]
    assert len(warnings) == 1


def test_session_restart_response(tmp_path: Path) -> None:
    """再起動を受け付ける（正常系）。"""
    # 準備
    access = serve.SessionAccess(
        status=lambda workspace_id, folder: {},
        restart=lambda workspace_id, account, resume: (
            202,
            {"session": "S-1", "status": "restarting", "warnings": []},
        ),
        reopen=lambda workspace_id: {},
    )
    context = _session_context(tmp_path, access)
    # 実行
    response = serve.session_restart_response(context, origin=None, body=b"")
    # 検証
    assert response.status == 202
    assert cast("object", json.loads(response.body)) == {"status": "restarting", "warnings": []}


@pytest.mark.parametrize(
    ("origin", "restart", "expected_status", "expected_stage", "expected_calls"),
    [
        pytest.param(
            "https://evil.example.test",
            _accepting_restart,
            403,
            None,
            0,
            id="origin",
        ),
        pytest.param(None, _refusing_restart, 409, "restarting", 1, id="restarting"),
    ],
)
def test_session_restart_response_when_refused(
    tmp_path: Path,
    origin: str | None,
    restart: Callable[..., tuple[int, dict[str, object]]],
    expected_status: int,
    expected_stage: str | None,
    expected_calls: int,
) -> None:
    """送信元が違う・再起動の途中は断る（異常系）。"""
    # 準備
    calls: list[object] = []

    def _restart(*args: object) -> tuple[int, dict[str, object]]:
        """呼ばれた ID を記録して、引き渡した操作を呼ぶ。"""
        calls.append(args[0])
        return restart(*args)

    access = serve.SessionAccess(
        status=lambda workspace_id, folder: {}, restart=_restart, reopen=lambda workspace_id: {}
    )
    context = _session_context(tmp_path, access)
    # 実行
    response = serve.session_restart_response(context, origin=origin, body=b"")
    # 検証
    assert response.status == expected_status
    assert as_dict(cast("object", json.loads(response.body))).get("stage") == expected_stage
    assert len(calls) == expected_calls


@pytest.mark.parametrize(
    ("body", "expected_call"),
    [
        pytest.param(b'{"account": "~/b", "resume": false}', ("~/b", False), id="account"),
        pytest.param(b"", (None, None), id="empty"),
    ],
)
def test_session_restart_response_with_account(
    tmp_path: Path, body: bytes, expected_call: tuple[str | None, bool | None]
) -> None:
    """本文の account と resume を指定して受け付ける（正常系）。"""
    # 準備
    calls: list[tuple[object, ...]] = []

    def _restart(*args: object) -> tuple[int, dict[str, object]]:
        """呼ばれた引数を記録して受け付ける。"""
        calls.append(args)
        return 202, {"session": "S-1", "status": "restarting", "warnings": []}

    access = serve.SessionAccess(
        status=lambda workspace_id, folder: {}, restart=_restart, reopen=lambda workspace_id: {}
    )
    context = _session_context(tmp_path, access)
    # 実行
    response = serve.session_restart_response(context, origin=None, body=body)
    # 検証
    assert response.status == 202
    assert [(account, resume) for _workspace_id, account, resume in calls] == [expected_call]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b'{"account": 1}', id="account-type"),
        pytest.param(b'{"resume": "yes"}', id="resume-type"),
        pytest.param(b"{not json", id="not-json"),
    ],
)
def test_session_restart_response_when_body_invalid(tmp_path: Path, body: bytes) -> None:
    """本文の型が誤りなら 422 で、再起動を呼ばない（異常系）。"""
    # 準備
    calls: list[object] = []

    def _restart(*args: object) -> tuple[int, dict[str, object]]:
        """呼ばれた ID を記録する。"""
        calls.append(args[0])
        return 202, {}

    access = serve.SessionAccess(
        status=lambda workspace_id, folder: {}, restart=_restart, reopen=lambda workspace_id: {}
    )
    context = _session_context(tmp_path, access)
    # 実行
    response = serve.session_restart_response(context, origin=None, body=body)
    # 検証
    assert response.status == 422
    assert as_dict(cast("object", json.loads(response.body)))["stage"] == "request"
    assert calls == []


def test_revision() -> None:
    """bump のたびに回数が進む（正常系）。"""
    # 準備
    revision = serve.Revision()
    before = revision.current()
    # 実行
    revision.bump()
    revision.bump()
    # 検証
    assert (before, revision.current()) == (0, 2)


def _recording_reopen(
    calls: list[str], reopen: Callable[[str], dict[str, object]]
) -> serve.SessionAccess:
    """開き直しを呼ばれた ID を記録してから引き渡した操作を呼ぶ、画面からのセッションの操作を作る。"""

    def _reopen(workspace_id: str) -> dict[str, object]:
        """呼ばれた ID を記録して、引き渡した操作を呼ぶ。"""
        calls.append(workspace_id)
        return reopen(workspace_id)

    return serve.SessionAccess(
        status=lambda workspace_id, folder: {},
        restart=lambda workspace_id, account, resume: (202, {}),
        reopen=_reopen,
    )


def _optional_reopen_access(
    calls: list[str], reopen: Callable[[str], dict[str, object]], *, has_access: bool
) -> serve.SessionAccess | None:
    """has_access が真なら開き直しを記録する操作を作り、偽なら None を返却する。"""
    # 操作を持たない配信の場合は None
    if not has_access:
        return None
    return _recording_reopen(calls, reopen)


def _reopened(workspace_id: str) -> dict[str, object]:
    """開き直す。"""
    return {}


def _refusing_reopen(status: int, stage: str) -> Callable[[str], dict[str, object]]:
    """引き渡したステータスコードと stage の ApiError を送出する開き直しの操作を作る。"""

    def _reopen(workspace_id: str) -> dict[str, object]:
        """開き直せないとして断る。"""
        raise errors.ApiError(status, stage, "開き直せません")

    return _reopen


@pytest.mark.parametrize(
    "reopen_body",
    [
        pytest.param({"id": "W-1", "reopened": True, "closed": False}, id="reopened"),
        pytest.param({"id": "W-1", "reopened": False, "closed": False}, id="already_open"),
    ],
)
def test_reopen_response(tmp_path: Path, reopen_body: dict[str, object]) -> None:
    """開き直しの応答をそのまま返却する（正常系）。"""
    # 準備
    calls: list[str] = []
    access = _recording_reopen(calls, lambda workspace_id: reopen_body)
    context = _session_context(tmp_path, access)
    # 実行
    response = serve.reopen_response(context, origin=None)
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == reopen_body
    assert calls == ["W-1"]


@pytest.mark.parametrize(
    ("origin", "has_access", "reopen", "expected_status", "expected_stage", "expected_calls"),
    [
        pytest.param(
            "https://evil.example.test",
            True,
            _reopened,
            403,
            None,
            0,
            id="origin",
        ),
        pytest.param(None, False, _reopened, 404, "workspace", 0, id="no_access"),
        pytest.param(None, True, _refusing_reopen(502, "source"), 502, "source", 1, id="source"),
        pytest.param(
            None, True, _refusing_reopen(404, "workspace"), 404, "workspace", 1, id="workspace"
        ),
    ],
)
def test_reopen_response_when_refused(
    tmp_path: Path,
    origin: str | None,
    *,
    has_access: bool,
    reopen: Callable[[str], dict[str, object]],
    expected_status: int,
    expected_stage: str | None,
    expected_calls: int,
) -> None:
    """送り元が違う・操作が無い・開き直せないときは断る（異常系）。"""
    # 準備
    calls: list[str] = []
    access = _optional_reopen_access(calls, reopen, has_access=has_access)
    context = _session_context(tmp_path, access)
    # 実行
    response = serve.reopen_response(context, origin=origin)
    # 検証
    assert response.status == expected_status
    assert as_dict(cast("object", json.loads(response.body))).get("stage") == expected_stage
    assert len(calls) == expected_calls


@pytest.mark.parametrize(
    ("reopened", "expected_revision", "expected_changed"),
    [
        pytest.param(True, 1, True, id="reopened"),
        pytest.param(False, 0, False, id="already_open"),
    ],
)
def test_reopen_response_when_no_session_file(
    tmp_path: Path, *, reopened: bool, expected_revision: int, expected_changed: bool
) -> None:
    """開き直したら session.json が無くても session を送信する契機を作る（正常系）。"""
    # 準備
    access = _recording_reopen(
        [], lambda workspace_id: {"id": "W-1", "reopened": reopened, "closed": False}
    )
    context = serve.ServeContext(
        root=tmp_path / "ws",
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder({}),
        workspace_id="W-1",
        sessions=access,
        state_root=tmp_path / "state",
    )
    signature = serve._session_signature(context)
    assert signature is not None
    mark_before = signature()
    # 実行
    serve.reopen_response(context, origin=None)
    # 検証
    assert context.session_revision.current() == expected_revision
    assert (signature() != mark_before) is expected_changed


# 読み込み直しの記録の開いた回の ID
RELOAD_PAGE_ID = "3f2a9c1e-8b7d-4c2a-9e1f-0a1b2c3d4e5f"


def _reload_entry(number: int, **changes: object) -> dict[str, object]:
    """開いた回 RELOAD_PAGE_ID の連番 number の、送信する形の読み込み直しの記録を作る（changes で値を上書きする）。"""
    entry: dict[str, object] = {
        "page_id": RELOAD_PAGE_ID,
        "seq": number,
        "at": "2026-12-03T05:50:00.123Z",
        "event": "pagehide",
        "phase": "recording",
        "recording_id": "9b1d2e3f-4a5b-4c6d-8e7f-0a1b2c3d4e5f",
        "detail": {"persisted": False},
    }
    entry.update(changes)
    return entry


def _reload_body(*entries: dict[str, object]) -> bytes:
    """記録の並びを要求の本文にする。"""
    return json.dumps({"entries": list(entries)}, ensure_ascii=False).encode("utf-8")


def _reload_context(root: Path, state_root: Path) -> serve.ServeContext:
    """状態のフォルダとワークスペースの ID を持つ、待ち受けない配信の文脈を作る。"""
    return serve.ServeContext(
        root=root,
        port=PORT,
        write_lock=threading.Lock(),
        settings=serve.SettingsHolder({}),
        workspace_id=workspace_id_of(root),
        state_root=state_root,
    )


def _reload_log_path(context: serve.ServeContext) -> Path:
    """文脈のワークスペースの読み込み直しの記録のファイルのパス。"""
    assert context.state_root is not None
    return state.workspace_dir(context.state_root, context.workspace_id) / state.RELOAD_LOG_FILE


def _reload_log_lines(context: serve.ServeContext) -> list[dict[str, object]]:
    """読み込み直しの記録のファイルの全行を JSON として読む。"""
    return [as_dict(cast("object", json.loads(line))) for line in _reload_log_path(context).read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize(
    "content_type",
    [pytest.param("application/json", id="json"), pytest.param("text/plain;charset=UTF-8", id="text_plain")],
)
def test_reload_log_response(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path, content_type: str
) -> None:
    """重複を除いて追記し、件数を返却する（正常系）。"""
    # 準備
    context = _reload_context(make_workspace(make_item("D-1")), tmp_path / "state")
    path = _reload_log_path(context)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"page_id": RELOAD_PAGE_ID, "seq": 1}) + "\n", encoding="utf-8")
    # 実行
    response = serve.reload_log_response(
        context,
        content_type=content_type,
        origin=None,
        body=_reload_body(_reload_entry(1), _reload_entry(2), _reload_entry(3)),
    )
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == {"appended": 2, "duplicates": 1, "truncated": 0, "rejected": 0}
    lines = _reload_log_lines(context)
    assert [line["seq"] for line in lines] == [1, 2, 3]
    assert "received_at" in lines[1]
    assert "received_at" in lines[2]


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param(_reload_entry(2, seq=0), id="seq_zero"),
        pytest.param(_reload_entry(2, seq=True), id="seq_bool"),
        pytest.param(_reload_entry(2, page_id="not-a-uuid"), id="page_id_not_uuid"),
        pytest.param(_reload_entry(2, event="Page-Open"), id="event_pattern"),
        pytest.param(_reload_entry(2, body="録音の文字"), id="extra_key"),
        pytest.param({key: value for key, value in _reload_entry(2).items() if key != "detail"}, id="missing_key"),
        pytest.param(_reload_entry(2, phase="stopped"), id="phase_unknown"),
        pytest.param(_reload_entry(2, detail=["x"]), id="detail_array"),
        pytest.param(_reload_entry(2, at="yesterday"), id="at_not_datetime"),
    ],
)
def test_reload_log_response_when_some_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    invalid: dict[str, object],
) -> None:
    """値の合わない記録だけを除いて追記する（正常系）。"""
    # 準備
    context = _reload_context(make_workspace(make_item("D-1")), tmp_path / "state")
    caplog.set_level("WARNING")
    # 実行
    response = serve.reload_log_response(
        context, content_type="application/json", origin=None, body=_reload_body(_reload_entry(1), invalid)
    )
    # 検証
    assert response.status == 200
    assert cast("object", json.loads(response.body)) == {"appended": 1, "duplicates": 0, "truncated": 0, "rejected": 1}
    rejected = [record for record in caplog.records if record.msg.startswith("mindstella.serve.reload_log_rejected ")]
    assert len(rejected) == 1
    assert "録音の文字" not in caplog.text
    assert "not-a-uuid" not in caplog.text


def test_reload_log_response_when_entry_too_large(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path
) -> None:
    """1 件の上限を超える記録は detail を置き換えて追記する（正常系）。"""
    # 準備
    context = _reload_context(make_workspace(make_item("D-1")), tmp_path / "state")
    # 実行
    response = serve.reload_log_response(
        context,
        content_type="application/json",
        origin=None,
        body=_reload_body(_reload_entry(1, detail={"value": "a" * 2000})),
    )
    # 検証
    assert response.status == 200
    assert as_dict(cast("object", json.loads(response.body)))["truncated"] == 1
    assert _reload_log_lines(context)[0]["detail"] == {"truncated": True}


@pytest.mark.parametrize(
    ("origin", "content_type", "body", "status"),
    [
        pytest.param("https://attacker.example", "application/json", _reload_body(_reload_entry(1)), 403, id="origin"),
        pytest.param(None, "text/html", _reload_body(_reload_entry(1)), 415, id="text_html"),
        pytest.param(None, "text/plain;charset=Shift_JIS", _reload_body(_reload_entry(1)), 415, id="shift_jis"),
        pytest.param(None, "application/json", b"[]", 400, id="array"),
        pytest.param(None, "application/json", b'{"entries": []}', 400, id="entries_empty"),
        pytest.param(None, "application/json", b"{broken", 400, id="not_json"),
    ],
)
def test_reload_log_response_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    tmp_path: Path,
    origin: str | None,
    content_type: str,
    body: bytes,
    status: int,
) -> None:
    """送信元・本文の構造が合わなければ何も追記しない（異常系）。"""
    # 準備
    context = _reload_context(make_workspace(make_item("D-1")), tmp_path / "state")
    # 実行
    response = serve.reload_log_response(context, content_type=content_type, origin=origin, body=body)
    # 検証
    assert response.status == status
    assert response.content_type == serve.PROBLEM_TYPE
    assert not _reload_log_path(context).exists()


def test_reload_log_response_when_write_fails(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """書き込めなければ 500（異常系）。"""
    # 準備
    context = _reload_context(make_workspace(make_item("D-1")), tmp_path / "state")

    def fail(*_args: object, **_kwargs: object) -> state.ReloadLogAppend:
        """書き込めない状態を再現する。"""
        msg = "Permission denied: reload-log.jsonl"
        raise PermissionError(msg)

    monkeypatch.setattr(serve.state, "append_reload_log", fail)
    # 実行
    response = serve.reload_log_response(
        context, content_type="application/json", origin=None, body=_reload_body(_reload_entry(1))
    )
    # 検証
    assert response.status == 500
    assert response.content_type == serve.PROBLEM_TYPE
    assert "Permission denied" in as_str(as_dict(cast("object", json.loads(response.body)))["detail"])


def test_endpoint_when_reload_log(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """読み込み直しの記録を受け付け、大きすぎる本文は受信せずに 413（正常系）。"""
    # 準備
    monkeypatch.setattr(serve, "ChangeDetector", FakeDetector)
    registry = serve.PreviewRegistry(threading.Lock(), port=PORT, state_root=tmp_path / "state")
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)
    context = registry.context_of(workspace_id_of(root))
    assert context is not None
    discards: list[None] = []
    monkeypatch.setattr(context.records_cache, "discard", fake_like(context.records_cache.discard)(lambda: discards.append(None)))
    too_large = b"x" * (serve.RELOAD_LOG_REQUEST_LIMIT + 1)
    try:
        # 実行
        with _client(registry) as client:
            accepted = client.post(
                f"{_base_of(url)}{serve.RELOAD_LOG_PATH}",
                content=_reload_body(_reload_entry(1)),
                headers={"Content-Type": "application/json"},
            )
            refused = client.post(
                f"{_base_of(url)}{serve.RELOAD_LOG_PATH}",
                content=too_large,
                headers={"Content-Type": "application/json"},
            )
    finally:
        registry.stop_all()
    # 検証
    assert accepted.status_code == 200
    assert len(_reload_log_lines(context)) == 1
    assert discards == []
    assert refused.status_code == 413
    assert refused.headers["Content-Type"] == serve.PROBLEM_TYPE
    assert len(_reload_log_lines(context)) == 1


def _external_doc(make_item: MakeItem, item_id: str, ref: str = "develop", path: str = "docs/a.md") -> dict[str, object]:
    """`body` を持たず、ext の ref のブランチの path を指す外部の資料の行を作る。"""
    item = make_item(item_id, external={"source": "ext", "ref": ref, "path": path})
    del item["body"]
    return item


def _fetched(status: Literal["ok", "missing", "unreachable"], body: str | None = None) -> ExternalResult:
    """外部の資料を取得した結果を作る。"""
    return ExternalResult(status=status, body=body, error=None if status == "ok" else "つながりません")


def _counting_fetch(calls: list[ExternalRef], results: list[ExternalResult]) -> Callable[..., ExternalResult]:
    """呼ばれた外部の文書の指定を記録し、並びの順に結果を返却する fetch_external_body の代わりを作る。"""

    def _fetch(ref: ExternalRef, *, port: int) -> ExternalResult:
        calls.append(ref)
        return results[len(calls) - 1]

    return _fetch


def test_external_targets(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配っているワークスペースの外部の資料をブランチごとにまとめる（正常系）。"""
    # 準備
    w1 = make_workspace(
        _external_doc(make_item, "A-1", path="docs/a.md"),
        _external_doc(make_item, "A-2", path="docs/b.md"),
        name="w1",
    )
    w2 = make_workspace(
        _external_doc(make_item, "A-1", path="docs/a.md"),
        _external_doc(make_item, "A-2", ref="main", path="docs/a.md"),
        name="w2",
    )
    registry.start(w1)
    registry.start(w2)
    # 実行
    targets = registry.external_targets()
    # 検証
    assert {key: sorted(roots) for key, roots in targets.items()} == {
        ("ext", "develop"): [w1.resolve(), w2.resolve()],
        ("ext", "main"): [w2.resolve()],
    }


def test_external_changed(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """そのブランチを指す配信だけを作り直させる（正常系）。"""
    # 準備
    w1 = make_workspace(_external_doc(make_item, "A-1"), name="w1")
    w2 = make_workspace(_external_doc(make_item, "A-1", ref="main"), name="w2")
    registry.start(w1)
    registry.start(w2)
    develop = ExternalRef(source="ext", ref="develop", path="docs/a.md")
    main = ExternalRef(source="ext", ref="main", path="docs/a.md")
    cache = registry._external_cache
    cache.put(w1.resolve(), develop, _fetched("ok", "本文"), generation=cache.generation(develop))
    cache.put(w2.resolve(), main, _fetched("ok", "本文"), generation=cache.generation(main))
    context1 = registry.context_of(workspace_id_of(w1))
    context2 = registry.context_of(workspace_id_of(w2))
    assert context1 is not None
    assert context2 is not None
    # 実行
    registry.external_changed("ext", "develop")
    # 検証
    assert (context1.external_revision.current(), context2.external_revision.current()) == (1, 0)
    assert registry._external_cache.get(w1.resolve(), develop) is None
    assert registry._external_cache.get(w2.resolve(), main) is not None


def test_records_response_with_external(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """外部の資料の結果を保持して使い回す（正常系）。"""
    # 準備
    context = _context(make_workspace(_external_doc(make_item, "A-1")))
    first_calls: list[ExternalRef] = []
    monkeypatch.setattr(external_docs, "fetch_external_body", _counting_fetch(first_calls, [_fetched("ok", "本文")]))
    first = serve.records_response(context)
    context.records_cache.discard()
    second_calls: list[ExternalRef] = []
    monkeypatch.setattr(external_docs, "fetch_external_body", _counting_fetch(second_calls, [_fetched("unreachable")]))
    # 実行
    second = serve.records_response(context)
    # 検証
    assert (first.status, second.status) == (200, 200)
    first_doc = as_dict(as_dict(as_dict(cast("object", json.loads(first.body)))["external_docs"])["A-1"])
    second_doc = as_dict(as_dict(as_dict(cast("object", json.loads(second.body)))["external_docs"])["A-1"])
    assert (first_doc["status"], first_doc["body"]) == ("ok", "本文")
    assert (second_doc["status"], second_doc["body"]) == ("ok", "本文")
    assert (len(first_calls), len(second_calls)) == (1, 0)


def test_records_response_releases_gate_while_fetching(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """外部の資料を問い合わせる間のみ、変更の検知との排他を解除する（正常系）。"""
    # 準備
    context = _context(make_workspace(_external_doc(make_item, "A-1")))
    gate = context.records_cache.gate
    compared: list[bool] = []
    releases: list[int] = []
    released = BuildGate.released

    def _compare() -> None:
        """比較に入れたことを記録する。"""
        with gate.comparing(wait_build=False):
            compared.append(True)

    def _fetch(_ref: ExternalRef, *, port: int) -> ExternalResult:
        """問い合わせの間に、別のスレッドで比較に入れるかを確認する。"""
        del port
        comparing = threading.Thread(target=_compare, daemon=True)
        comparing.start()
        comparing.join(HTTP_TIMEOUT_SEC)
        return _fetched("ok", "本文")

    def _counting(counted: BuildGate) -> contextlib.AbstractContextManager[None]:
        """呼ばれた回数を数えて元の関数を呼ぶ。"""
        releases.append(1)
        return released(counted)

    monkeypatch.setattr(external_docs, "fetch_external_body", _fetch)
    monkeypatch.setattr(BuildGate, "released", _counting)
    # 実行
    serve.records_response(context)
    context.records_cache.discard()
    serve.records_response(context)
    # 検証
    assert compared == [True]
    assert len(releases) == 1


def test_records_response_when_ref_lookup_slow(make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """問い合わせの終了を待たずに返却した ref を含む応答は保持せず、終わった後の取得で新しいバージョンにする（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"mdmark.version_wait": 0.05})
    opened = threading.Event()

    def _fetch() -> str:
        """合図の後に返却する。"""
        opened.wait(10)
        return "0.15.0-develop.g1bfec6d"

    resolver = mdmark_ref.MdmarkRefResolver(fetch=_fetch, check=lambda _ref: None)
    monkeypatch.setattr(mdmark_ref, "_resolver", resolver)
    context = _context(make_workspace())
    # 実行
    first = serve.records_response(context)
    opened.set()
    resolver.resolve("latest", wait_for_result=True)
    second = serve.records_response(context)
    third = serve.records_response(context, lambda *_args, **_options: pytest.fail("保持した応答を使用していません"))
    # 検証
    refs = [as_dict(cast("object", json.loads(response.body)))["mdmark_ref"] for response in (first, second, third)]
    assert refs == ["develop", "0.15.0-develop.g1bfec6d", "0.15.0-develop.g1bfec6d"]


def test_records_response_when_external_unreachable(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """unreachable を含む応答は保持しない（正常系）。"""
    # 準備
    context = _context(make_workspace(_external_doc(make_item, "A-1")))
    calls: list[ExternalRef] = []
    monkeypatch.setattr(
        external_docs, "fetch_external_body", _counting_fetch(calls, [_fetched("unreachable"), _fetched("ok", "本文")])
    )
    # 実行
    first = serve.records_response(context)
    second = serve.records_response(context)
    # 検証
    assert as_dict(as_dict(as_dict(cast("object", json.loads(first.body)))["external_docs"])["A-1"])["status"] == "unreachable"
    assert as_dict(as_dict(as_dict(cast("object", json.loads(second.body)))["external_docs"])["A-1"])["status"] == "ok"
    assert first.headers["ETag"] != second.headers["ETag"]
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("item_id", "result", "expected_status", "expected_value", "expected_checks"),
    [
        pytest.param("A-1", ExternalResult(status="ok", uncommittable="r"), 200, "r", 1, id="ok"),
        pytest.param("A-1", ExternalResult(status="missing", error="ありません"), 404, "ありません", 1, id="missing"),
        pytest.param(
            "A-1", ExternalResult(status="no_body", error="本文がありません"), 404, "本文がありません", 1, id="no_body"
        ),
        pytest.param(
            "A-1", ExternalResult(status="unreachable", error="つながりません"), 502, "つながりません", 1, id="unreachable"
        ),
        pytest.param("A-2", ExternalResult(status="ok"), 404, "A-2", 0, id="not_external"),
        pytest.param("A-9", ExternalResult(status="ok"), 404, "A-9", 0, id="unknown_id"),
    ],
)
def test_commit_check_response(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    item_id: str,
    result: ExternalResult,
    expected_status: int,
    expected_value: str,
    expected_checks: int,
) -> None:
    """確認の結果ごとのステータスを返却する（正常系）。"""
    # 準備
    context = _context(make_workspace(_external_doc(make_item, "A-1"), make_item("A-2")))
    checks: list[int] = []
    monkeypatch.setattr(serve, "check_external_commit", ignoring_args(lambda: checks.append(1) or result))
    # 実行
    response = serve.commit_check_response(context, item_id)
    # 検証
    payload = as_dict(cast("object", json.loads(response.body)))
    assert response.status == expected_status
    assert expected_value in as_str(payload.get("uncommittable") or payload["detail"])
    assert len(checks) == expected_checks


def test_reload_response_clears_external(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object]
) -> None:
    """設定の再読み込みで外部の資料の結果を捨てる（正常系）。"""
    # 準備
    root = make_workspace()
    context = _context(root, valid_settings)
    held = ExternalRef(source="ext", ref="develop", path="docs/a.md")
    cache = context.external_cache
    cache.put(root, held, _fetched("ok", "本文"), generation=cache.generation(held))
    # 実行
    response = serve.reload_response(context, origin=None)
    # 検証
    assert response.status == 200
    assert context.external_cache.get(root, held) is None


def _hook_skipped(caplog: pytest.LogCaptureFixture) -> list[str]:
    """フックを呼ばずに記録した `mindstella.preview.hook_skipped` のメッセージを返却する。"""
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("mindstella.preview.hook_skipped")]


def test_load_external_access_when_skip_hooks() -> None:
    """隔てた起動でもフックのコマンドを取得し、呼ばない指定を持たせる（正常系）。"""
    # 準備
    environ = {"MINDSTELLA_PREVIEW_START_HOOK": "pub add", "MINDSTELLA_PREVIEW_STOP_HOOK": "pub rm"}
    # 実行
    result = serve.load_external_access(environ, skip_hooks=True)
    # 検証
    assert result.start_hook == ("pub", "add")
    assert result.stop_hook == ("pub", "rm")
    assert result.skip_hooks is True


def test_stop_all_when_hooks_skipped(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """隔てた起動では配り始めも止めるときもフックを呼ばない（正常系）。"""
    # 準備
    calls = _record_hook_calls(monkeypatch)
    waited: list[list[tuple[subprocess.Popen[bytes] | None, preview_hooks.HookTarget]]] = []

    def fake_wait_hooks(
        hooks: list[tuple[subprocess.Popen[bytes] | None, preview_hooks.HookTarget]],
        *,
        stop_deadline: float | None = None,
    ) -> None:
        """待ったフックを記録する。"""
        waited.append(list(hooks))

    monkeypatch.setattr(preview_hooks, "wait_hooks", fake_wait_hooks)
    registry = make_registry(serve.ExternalAccess(start_hook=("start",), stop_hook=("stop",), skip_hooks=True))
    root = make_workspace(make_item("D-1"), name="first")
    caplog.set_level("INFO")
    # 実行
    registry.start(root)
    registry.stop_all()
    # 検証
    assert calls == []
    assert waited in ([], [[]])
    assert _hook_skipped(caplog) == [
        "mindstella.preview.hook_skipped kind=start name=first",
        "mindstella.preview.hook_skipped kind=stop name=first",
    ]


@pytest.mark.parametrize(
    ("start_hook", "stop_hook", "skip_hooks", "kind", "expected", "skipped"),
    [
        pytest.param(
            ("pub",),
            (),
            True,
            "start",
            (),
            ["mindstella.preview.hook_skipped kind=start name=kakeibo"],
            id="skipped",
        ),
        pytest.param(("pub",), (), True, "stop", (), [], id="no_command"),
        pytest.param((), ("rm",), False, "stop", ("rm",), [], id="not_isolated"),
    ],
)
def test_hook_command(
    make_registry: Callable[[serve.ExternalAccess], serve.PreviewRegistry],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    start_hook: tuple[str, ...],
    stop_hook: tuple[str, ...],
    *,
    skip_hooks: bool,
    kind: Literal["start", "stop"],
    expected: tuple[str, ...],
    skipped: list[str],
) -> None:
    """隔てた起動ではコマンドがあっても記録して空を返却する（正常系）。"""
    # 準備
    registry = make_registry(
        serve.ExternalAccess(start_hook=start_hook, stop_hook=stop_hook, skip_hooks=skip_hooks)
    )
    root = tmp_path / "kakeibo"
    caplog.set_level("INFO")
    # 実行
    result = registry._hook_command(kind, root)
    # 検証
    assert result == expected
    assert _hook_skipped(caplog) == skipped


# 利用者が残した TH-1 の keep
USER_KEEP = {
    "author": "user",
    "reason": None,
    "created": "2026-10-12T01:00:00+00:00",
    "last_post": "TH-1-1",
}


@pytest.mark.parametrize(
    ("thread_overrides", "data", "expected_kept"),
    [
        pytest.param({}, {"status": "keep"}, True, id="keep"),
        pytest.param({"keep": USER_KEEP}, {"status": "open"}, False, id="release"),
    ],
)
def test_patch_thread_status_when_keep(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_overrides: dict[str, object],
    data: dict[str, object],
    *,
    expected_kept: bool,
) -> None:
    """残す指定を付け、オープンの指定で解除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", **thread_overrides))
    # 実行
    result = serve.patch_thread_status(root, "TH-1", data)
    # 検証
    assert result == {"id": "TH-1", "status": "open", "kept": expected_kept, "changed": True}
    saved = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))))
    assert ("keep" in as_dicts(saved["items"])[0]) is expected_kept


@pytest.mark.parametrize(
    ("status", "data", "expected"),
    [
        pytest.param("closed", {"status": "keep"}, "ThreadKeepRejectedError", id="closed"),
        pytest.param("open", {"status": "keep", "reason": "a"}, "ArgumentError", id="with_reason"),
    ],
)
def test_patch_thread_status_when_keep_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    status: str,
    data: dict[str, object],
    expected: str,
) -> None:
    """クローズのスレッドと、理由を持つ指定は断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", status=status))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行
    outcome = _patch_outcome(root, "TH-1", data)
    # 検証
    assert outcome == expected
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


def test_write_response_when_git_locked(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """Git の操作の途中の合図を受けたら、処理を初めから呼び直す（正常系）。"""
    # 準備
    calls: list[dict[str, object]] = []

    def _handle(_root: Path, data: dict[str, object]) -> dict[str, object] | None:
        """1 回目のみ、待つ合図を送出する。"""
        calls.append(data)
        # 1 回目: Git の操作の途中とする
        if len(calls) == 1:
            msg = "/x/index.lock"
            raise errors.GitLockedError(msg)
        return {"ok": True}

    # 実行
    response = serve.write_response(
        _context(make_workspace(make_item("D-1"))),
        content_type="application/json",
        origin=None,
        body=_post_body(a=1),
        handle=_handle,
        status=201,
    )
    # 検証
    assert (response.status, response.body) == (201, b'{"ok": true}')
    assert calls == [{"a": 1}, {"a": 1}]


def test_edits_save_response_when_git_locked(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git の操作の途中の合図を受けたら、保存を初めから呼び直す（正常系）。"""
    # 準備
    calls: list[str] = []

    def _save(*_args: object, **_kwargs: object) -> dict[str, object]:
        """1 回目のみ、待つ合図を送出する。"""
        calls.append("save")
        # 1 回目: Git の操作の途中とする
        if len(calls) == 1:
            msg = "/x/index.lock"
            raise errors.GitLockedError(msg)
        return {"set": "V-1"}

    monkeypatch.setattr(serve, "save_edits", _save)
    # 実行
    response = serve.edits_save_response(_context(make_workspace(make_item("D-1"))), origin=None)
    # 検証
    assert (response.status, response.body, calls) == (200, b'{"set": "V-1"}', ["save", "save"])
