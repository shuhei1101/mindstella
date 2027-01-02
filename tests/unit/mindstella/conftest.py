"""パッケージ mindstella の単体テストの共通 fixture（ワークスペースの fixture は tests/workspace_fixtures.py）。"""

from __future__ import annotations

import logging
import os
import socket
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

import port_helpers

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fixture_types import (
        FailingReplace,
        FailingUnlink,
        FailingWriteText,
        PatchPluginVersion,
        StartDetector,
    )
    from mindstella.features.change_detection.change_detection import ChangeDetector

# このファイルを基準にしたリポジトリの直下（tests/unit/mindstella の 3 つ上）
REPO_ROOT_PARENT_DEPTH = 3
PLUGIN_DIR = Path(__file__).resolve().parents[REPO_ROOT_PARENT_DEPTH] / "plugins" / "mindstella"

# 端末で動く project-index の既定のポート
LIVE_PROJECT_INDEX_PORT = 8786

# パッケージ mindstella はインストールせず、ソースコードのフォルダから読み込む
sys.path.insert(0, str(PLUGIN_DIR / "src"))


@pytest.fixture(autouse=True)
def isolate_state_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """常駐サーバーの状態のフォルダ（前回参照した時点など）を、テストごとの一時フォルダの下に向ける。"""
    state_home = tmp_path / "state-home"
    monkeypatch.setenv("XDG_STATE_HOME", str(state_home))
    return state_home


@pytest.fixture(autouse=True)
def isolate_config_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """MindStella の設定のフォルダ（共通の毎回守らせる決まりなど）を、テストごとの一時フォルダの下に向ける。"""
    config_home = tmp_path / "config-home"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    return config_home


@pytest.fixture(autouse=True)
def isolate_config_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """設定の固定の既定値をテスト用の値にし、配布する既定値のファイルの値が変わってもテストの結果が変わらないようにする。"""
    from wait_helpers import apply_test_defaults

    apply_test_defaults(monkeypatch)


@pytest.fixture(autouse=True)
def block_live_project_index(monkeypatch: pytest.MonkeyPatch) -> None:
    """端末で動く project-index の既定のポートへの接続を、テストの失敗にする（全ての配信元の再読み込みなどを本物に実行させない）。"""
    connect = socket.socket.connect

    def _connect(self: socket.socket, address: tuple[str, int] | str | bytes) -> None:
        """既定のポートへの接続だけを断り、ほかは本物の接続を呼ぶ。"""
        if isinstance(address, tuple) and address[1] == LIVE_PROJECT_INDEX_PORT:
            msg = f"端末の project-index へつなごうとしました: {address}"
            raise AssertionError(msg)
        connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", _connect)


@pytest.fixture(autouse=True)
def offline_mdmark_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    """mdmark の latest の解決で npm registry に問い合わせず、問い合わせられないときの ref（develop）にする。

    解決器は常駐サーバーに 1 つで問い合わせの結果を保持するため、テストごとに作り直させる。
    """
    from mindstella.integrations.mdmark import mdmark_ref

    def _unreachable() -> str:
        msg = "単体テストでは問い合わせない"
        raise mdmark_ref.RefLookupError(msg, retry_at=None)

    monkeypatch.setattr(mdmark_ref, "fetch_develop_version", _unreachable, raising=False)
    monkeypatch.setattr(mdmark_ref, "_resolver", None)


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """ロガーの出力先・水準と捕捉されない例外のフックを、テストの後に元へ戻す。"""
    root = logging.getLogger()
    handlers = list(root.handlers)
    loggers = [root, *(logging.getLogger(name) for name in ("httpx2", "httpx", "uvicorn.access"))]
    levels = [logger.level for logger in loggers]
    hooks = (sys.excepthook, threading.excepthook)
    yield
    for handler in [handler for handler in root.handlers if handler not in handlers]:
        root.removeHandler(handler)
        handler.close()
    for logger, level in zip(loggers, levels, strict=True):
        logger.setLevel(level)
    sys.excepthook, threading.excepthook = hooks


@pytest.fixture
def plugin_dir() -> Path:
    """プラグインのフォルダ（plugins/mindstella）を返却する。"""
    return PLUGIN_DIR


@pytest.fixture
def patch_plugin_version(monkeypatch: pytest.MonkeyPatch) -> PatchPluginVersion:
    """read_plugin_version を、引き渡したバージョンを返却する関数に差し替える関数を返却する。"""

    def _install(text: str) -> None:
        """バージョンの解釈・移し替えのモジュールが持つ read_plugin_version を、text のバージョンを返却するものに差し替える。"""
        # 移し替えのモジュールを読み込めない間も、他のテストの収集を止めないよう、使用するときに読み込む
        from mindstella.features.migration import migrator
        from mindstella.shared import versions

        version = versions.parse_release_version(text)

        def _read_plugin_version(*args: object, **kwargs: object) -> object:
            """プラグインのバージョンのファイルを読み込まずに、決めたバージョンを返却する。"""
            return version

        # バージョンのモジュールの関数と、移し替えのモジュールが名前で取り込んだ関数の両方を差し替える
        monkeypatch.setattr(versions, "read_plugin_version", _read_plugin_version)
        monkeypatch.setattr(migrator, "read_plugin_version", _read_plugin_version, raising=False)

    return _install


@pytest.fixture
def failing_replace() -> FailingReplace:
    """指定したファイル名への置き換えだけを OSError にする os.replace の代わりを作る関数を返却する。"""
    # monkeypatch で差し替える前の本物を記録する
    real_replace = os.replace

    def _build(target_name: str) -> Callable[[str | Path, str | Path], None]:
        """置き換え先が target_name のときだけ失敗する関数を返却する。"""

        def _replace(src: str | Path, dst: str | Path) -> None:
            """置き換え先の名前を確認して、失敗させるか本物に任せるかを決める。"""
            # 失敗させる対象のファイルへの置き換え
            if Path(dst).name == target_name:
                msg = "置き換えできません"
                raise OSError(msg)
            # それ以外は本物で置き換える
            real_replace(src, dst)

        return _replace

    return _build


@pytest.fixture
def failing_write_text(monkeypatch: pytest.MonkeyPatch) -> FailingWriteText:
    """指定したファイル名への Path.write_text だけを OSError にする関数を返却する。"""
    # monkeypatch で差し替える前の本物を記録する
    real_write_text = Path.write_text

    def _install(target_name: str) -> None:
        """Path.write_text を、target_name のときだけ失敗するものに差し替える。"""

        def _write_text(
            self: Path,
            data: str,
            encoding: str | None = None,
            errors: str | None = None,
            newline: str | None = None,
        ) -> int:
            """書き込む先の名前を確認して、失敗させるか本物に任せるかを決める。"""
            # 失敗させる対象のファイルへの書き込み
            if self.name == target_name:
                msg = "書き込めません"
                raise OSError(msg)
            # それ以外は本物で書き込む
            return real_write_text(self, data, encoding=encoding, errors=errors, newline=newline)

        monkeypatch.setattr(Path, "write_text", _write_text)

    return _install


@pytest.fixture
def failing_unlink(monkeypatch: pytest.MonkeyPatch) -> FailingUnlink:
    """指定したファイル名への Path.unlink だけを PermissionError にする関数を返却する。"""
    # monkeypatch で差し替える前の本物を記録する
    real_unlink = Path.unlink

    def _install(target_name: str) -> None:
        """Path.unlink を、target_name のときだけ失敗するものに差し替える。"""

        def _unlink(self: Path, *, missing_ok: bool = False) -> None:
            """削除する先の名前を確認して、失敗させるか本物に任せるかを決める。"""
            # 失敗させる対象のファイルを削除するとき
            if self.name == target_name:
                raise PermissionError(13, "権限がありません")
            # それ以外は本物で削除する
            real_unlink(self, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", _unlink)

    return _install


@pytest.fixture
def free_port() -> int:
    """127.0.0.1 の空きポートを、同じ端末のほかの pytest のプロセスと重ならないように 1 つ選んで返却する。"""
    return port_helpers.free_port()


@pytest.fixture
def listening_port() -> Iterator[int]:
    """127.0.0.1 で待ち受けたままのポートの番号を返却し、テストの後に閉じる。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupier:
        occupier.bind(("127.0.0.1", 0))
        occupier.listen()
        yield int(cast("tuple[str, int]", occupier.getsockname())[1])


class _IdleThread:
    """start を呼んでも何もしないスレッドの代わり（変更の検知の確認はテストから呼ぶ）。"""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """引き渡した引数は使用しない。"""

    def start(self) -> None:
        """何もしない。"""

    def join(self, timeout: float | None = None) -> None:
        """何もしない。"""


@pytest.fixture
def start_detector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[StartDetector]:
    """スレッドを起動せずに、引き渡したワークスペースの変更の検知を始める関数を返却し、テストの後に止める。"""
    from mindstella.features.change_detection import change_detection
    from mindstella.server import wiring

    started: list[ChangeDetector] = []

    def _start(root: Path) -> ChangeDetector:
        """変更の検知を始め、後で止めるために記録する。"""
        monkeypatch.setattr(change_detection.threading, "Thread", _IdleThread)
        detector = change_detection.ChangeDetector(
            root,
            tmp_path / "state",
            threading.Lock(),
            enter_notice=lambda _root, _text: None,
            has_background_work=wiring.has_background_work,
        )
        detector.start()
        started.append(detector)
        return detector

    yield _start
    for detector in reversed(started):
        detector.stop()
