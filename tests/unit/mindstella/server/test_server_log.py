"""server_log.py（常駐サーバーの記録の出力先・上限と、捕捉されない例外の記録）の単体テスト。"""

from __future__ import annotations

import logging
import sys
import threading
from typing import TYPE_CHECKING

import pytest

from fakes import ignoring_args
from mindstella.server import server_log

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

# 捕捉されない例外の記録のイベント名
UNCAUGHT_EVENT = "mindstella.server.uncaught_exception"

# 切り詰めのテストで使用する上限のバイト数
SMALL_LIMIT = 1000


# どのテストも、ロガーと例外のフックを終えるときに元へ戻す
pytestmark = pytest.mark.usefixtures("restore_logging")


def _clear_handlers() -> None:
    """起動した直後と同じく、ルートのロガーに出力先が無いところから始める。"""
    logging.getLogger().handlers = []


@pytest.fixture
def make_handler(tmp_path: Path) -> Iterator[Callable[[int, int], server_log.ByteLimitedFileHandler]]:
    """`tmp_path` の server.log へ書く、上限と世代の数を決めた出力先を作る関数を返却する。"""
    handlers: list[server_log.ByteLimitedFileHandler] = []

    def _make(max_bytes: int, backup_count: int) -> server_log.ByteLimitedFileHandler:
        """上限のバイト数と古い世代の数を決めた出力先を作る。"""
        handler = server_log.ByteLimitedFileHandler(
            tmp_path / "server.log", maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        handlers.append(handler)
        return handler

    yield _make
    for handler in handlers:
        handler.close()


def _record(message: str) -> logging.LogRecord:
    """本文だけを持つ INFO の記録を作る。"""
    return logging.LogRecord("mindstella.x", logging.INFO, __file__, 1, message, None, None)


def _read(path: Path) -> str:
    """記録のファイルの中身を返却する。"""
    return path.read_text(encoding="utf-8")


def test_should_rollover_when_multibyte(
    tmp_path: Path, make_handler: Callable[[int, int], server_log.ByteLimitedFileHandler]
) -> None:
    """文字数では収まり、バイト数では超える行の前に世代を移す（正常系）。"""
    # 準備
    handler = make_handler(100, 3)
    # 実行
    handler.emit(_record("a" * 20))
    handler.emit(_record("あ" * 30))
    # 検証
    assert _read(tmp_path / "server.log.1") == "a" * 20 + "\n"
    assert _read(tmp_path / "server.log") == "あ" * 30 + "\n"


def test_should_rollover_when_backups_full(
    tmp_path: Path, make_handler: Callable[[int, int], server_log.ByteLimitedFileHandler]
) -> None:
    """古い世代を 3 つまで残し、最も古いものを削除する（正常系）。"""
    # 準備
    handler = make_handler(5, 3)
    # 実行
    handler.emit(_record("1 行目"))
    handler.emit(_record("2 行目"))
    handler.emit(_record("3 行目"))
    handler.emit(_record("4 行目"))
    handler.emit(_record("5 行目"))
    # 検証
    names = ["server.log", "server.log.1", "server.log.2", "server.log.3"]
    assert [_read(tmp_path / name) for name in names] == ["5 行目\n", "4 行目\n", "3 行目\n", "2 行目\n"]
    assert not (tmp_path / "server.log.4").exists()


def test_configure_logging_when_file(tmp_path: Path) -> None:
    """指定したファイルへ書き、要求ごとの行を残さない（正常系）。"""
    # 準備
    log_file = tmp_path / "logs" / "server.log"
    # 実行
    server_log.configure_logging({"MINDSTELLA_LOG_FILE": str(log_file)})
    logging.getLogger("mindstella.x").info("運用の行")
    logging.getLogger("httpx2").info("要求の行 1")
    logging.getLogger("httpx").info("要求の行 2")
    logging.getLogger("uvicorn.access").info("要求の行 3")
    # 検証
    lines = _read(log_file).splitlines()
    assert len(lines) == 1
    assert "運用の行" in lines[0]
    assert "mindstella.x" in lines[0]


@pytest.mark.parametrize(
    "environ", [pytest.param({}, id="missing"), pytest.param({"MINDSTELLA_LOG_FILE": ""}, id="empty")]
)
def test_configure_logging_when_no_env(environ: dict[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    """環境変数が無ければ標準エラーへ書く（正常系）。"""
    # 準備
    _clear_handlers()
    hook = sys.excepthook
    # 実行
    server_log.configure_logging(environ)
    logging.getLogger("mindstella.x").info("運用の行")
    # 検証
    assert "運用の行" in capsys.readouterr().err
    assert sys.excepthook is hook


def test_configure_logging_when_unwritable(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """開けなければ標準エラーへ書いて続ける（異常系）。"""
    # 準備
    folder = tmp_path / "server.log"
    folder.mkdir()
    _clear_handlers()
    # 実行
    server_log.configure_logging({"MINDSTELLA_LOG_FILE": str(folder)})
    logging.getLogger("mindstella.x").info("その後の行")
    # 検証
    err = capsys.readouterr().err
    first = next(line for line in err.splitlines() if "mindstella.server.log_file_unavailable" in line)
    assert f"path={folder}" in first
    assert "reason=[Errno" in first
    assert "その後の行" in err


def test_configure_logging_when_oversized(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """上限を超えて残っていた今のファイルと古い世代を切り詰めてから書く（正常系）。"""
    # 準備
    monkeypatch.setattr(server_log, "LOG_MAX_BYTES", SMALL_LIMIT)
    log_file = tmp_path / "server.log"
    log_file.write_text("今のファイルの行\n" * 100, encoding="utf-8")
    (tmp_path / "server.log.1").write_text("上限以内の行\n", encoding="utf-8")
    (tmp_path / "server.log.2").write_text("古い世代の行\n" * 100, encoding="utf-8")
    # 実行
    server_log.configure_logging({"MINDSTELLA_LOG_FILE": str(log_file)})
    # 検証
    assert 0 < log_file.stat().st_size <= SMALL_LIMIT
    assert _read(log_file).splitlines()[0] == "今のファイルの行"
    assert 0 < (tmp_path / "server.log.2").stat().st_size <= SMALL_LIMIT
    assert _read(tmp_path / "server.log.2").splitlines()[0] == "古い世代の行"
    assert _read(tmp_path / "server.log.1") == "上限以内の行\n"


def _write_log(path: Path, content: bytes | None) -> None:
    """記録のファイルを書き込む（None なら作らない）。"""
    if content is not None:
        path.write_bytes(content)


def _read_log(path: Path) -> bytes | None:
    """記録のファイルの中身を返却する（無ければ None）。"""
    return path.read_bytes() if path.exists() else None


@pytest.mark.parametrize(
    ("before", "limit", "expected"),
    [
        pytest.param(b"aaaa\nbbbb\ncccc\n", 7, b"cccc\n", id="middle_of_line"),
        pytest.param(b"aaaa\nbbbb\ncccc\n", 10, b"bbbb\ncccc\n", id="head_of_line"),
        pytest.param(b"aaaa\nbbbb\ncccc\n", 15, b"aaaa\nbbbb\ncccc\n", id="within_limit"),
        pytest.param(None, 10, None, id="missing"),
    ],
)
def test_trim_log(tmp_path: Path, before: bytes | None, limit: int, expected: bytes | None) -> None:
    """末尾の行だけを残す（正常系）。"""
    # 準備
    path = tmp_path / "server.log"
    _write_log(path, before)
    # 実行
    server_log.trim_log(path, limit)
    # 検証
    assert _read_log(path) == expected
    assert [entry.name for entry in tmp_path.iterdir() if entry.name != "server.log"] == []


def test_trim_log_when_no_newline(tmp_path: Path) -> None:
    """上限の中に改行が無ければ空にする（正常系）。"""
    # 準備
    path = tmp_path / "server.log"
    path.write_bytes(b"a" * 20)
    # 実行
    server_log.trim_log(path, 10)
    # 検証
    assert path.read_bytes() == b""


def test_trim_log_when_replace_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """置き換えられなければ削除する（異常系）。"""
    # 準備
    path = tmp_path / "server.log"
    path.write_bytes(b"aaaa\nbbbb\ncccc\n")

    def _failing_replace(*_args: object) -> None:
        """置き換えられないとして OSError を送出する。"""
        msg = "置き換えられません"
        raise OSError(msg)

    monkeypatch.setattr(server_log.os, "replace", _failing_replace)
    # 実行
    server_log.trim_log(path, 7)
    # 検証
    assert list(tmp_path.iterdir()) == []


def _call_main_hook(error: BaseException) -> None:
    """メインのスレッドで捕捉されない例外が出たときと同じ引数で `sys.excepthook` を呼ぶ。"""
    sys.excepthook(type(error), error, error.__traceback__)


def _raise_in_thread(error: BaseException) -> None:
    """別のスレッドで例外を送出し、終わるのを待つ。"""

    def _target() -> None:
        """引き渡された例外を送出する。"""
        raise error

    thread = threading.Thread(target=_target, name="worker")
    thread.start()
    thread.join()


@pytest.mark.parametrize(
    ("fail", "thread_name"),
    [
        pytest.param(_call_main_hook, "MainThread", id="main"),
        pytest.param(_raise_in_thread, "worker", id="thread"),
    ],
)
def test_install_exception_hooks(
    fail: Callable[[BaseException], None],
    thread_name: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """どちらのスレッドの例外もスタックトレースつきで 1 回記録し、元のフックを呼ぶ（正常系）。"""
    # 準備
    called: list[str] = []
    monkeypatch.setattr(sys, "excepthook", ignoring_args(lambda: called.append("元のフック")))
    monkeypatch.setattr(threading, "excepthook", ignoring_args(lambda: called.append("元のフック")))
    # 実行
    server_log.install_exception_hooks()
    fail(RuntimeError("落ちました"))
    # 検証
    records = [record for record in caplog.records if record.getMessage().startswith(UNCAUGHT_EVENT)]
    assert len(records) == 1
    assert records[0].levelno == logging.CRITICAL
    assert f"thread={thread_name}" in records[0].getMessage()
    assert records[0].exc_info is not None
    assert records[0].exc_info[0] is RuntimeError
    assert called == ["元のフック"]


@pytest.mark.parametrize(
    "error",
    [pytest.param(SystemExit(0), id="system_exit"), pytest.param(KeyboardInterrupt(), id="keyboard_interrupt")],
)
def test_install_exception_hooks_when_exit(
    error: BaseException, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """終了の例外は記録しない（正常系）。"""
    # 準備
    called: list[str] = []
    monkeypatch.setattr(sys, "excepthook", ignoring_args(lambda: called.append("元のフック")))
    # 実行
    server_log.install_exception_hooks()
    _call_main_hook(error)
    # 検証
    assert [record for record in caplog.records if record.getMessage().startswith(UNCAUGHT_EVENT)] == []
    assert called == ["元のフック"]
