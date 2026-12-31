"""常駐サーバーの記録の出力先・上限・記録する範囲と、捕捉されない例外の記録を設定する。"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import TracebackType

_logger = logging.getLogger("mindstella.server")

# 記録を書き込むファイルのパスを受け取る環境変数の名前（ensure_server.py の同じ名前の定数と合わせる）
LOG_FILE_ENV = "MINDSTELLA_LOG_FILE"

# 記録のファイル 1 つの上限のバイト数
LOG_MAX_BYTES = 5 * 1024 * 1024

# 残す古い世代の数（`.1`〜`.3`）
LOG_BACKUP_COUNT = 3

# 要求ごとに 1 行を出すため、水準を WARNING にするロガーの名前
QUIET_LOGGERS = ("httpx2", "httpx", "uvicorn.access")

# 記録しない、プロセスを終えるための例外
_EXIT_EXCEPTIONS = (SystemExit, KeyboardInterrupt)


class ByteLimitedFileHandler(logging.handlers.RotatingFileHandler):
    """次の 1 行を UTF-8 で書き込むと上限を超えるときに世代を移す記録の出力先。"""

    @override
    def shouldRollover(self, record: logging.LogRecord) -> bool:
        """今のファイルの大きさと、次の行の UTF-8 のバイト数の合計が上限を超えるかを返却する。"""
        path = Path(self.baseFilename)
        size = path.stat().st_size if path.is_file() else 0
        # 今のファイルが空: 行が上限より長くても、空の世代を残さないよう移さない
        if size == 0:
            return False
        line = f"{self.format(record)}{self.terminator}".encode()
        return size + len(line) > self.maxBytes


def configure_logging(environ: Mapping[str, str]) -> None:
    """記録を環境変数が指すファイルか標準エラーへ INFO で書き込むようにし、要求ごとの行を出すロガーを抑える。"""
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    value = environ.get(LOG_FILE_ENV) or ""
    # ファイルの指定が無い（一時の常駐サーバー・テスト）: 標準エラーへ書き込む
    if not value:
        _log_to_stderr()
        return
    path = Path(value)
    try:
        handler = _open_log_file(path)
    except OSError as error:
        # ファイルを開けない: 標準エラーへ書き込み、起動は続ける
        _log_to_stderr()
        _logger.warning(
            "mindstella.server.log_file_unavailable path=%s reason=%s",
            value,
            error,
            extra={"path": value, "reason": str(error)},
        )
    else:
        handler.setFormatter(logging.Formatter(logging.BASIC_FORMAT))
        root = logging.getLogger()
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    install_exception_hooks()


def trim_log(path: Path, limit: int) -> None:
    """上限を超えるファイルを、行の途中で切れないように末尾の上限以内へ切り詰める。"""
    # 無いか上限以内: 何もしない
    if not path.is_file() or path.stat().st_size <= limit:
        return
    temp = path.with_name(f".{path.name}.tmp")
    try:
        temp.write_bytes(_tail_lines(path, limit))
        os.replace(temp, path)
    except OSError:
        # 切り詰められない: 上限を超えたまま残さず、元のファイルごと削除する
        temp.unlink(missing_ok=True)
        path.unlink(missing_ok=True)


def install_exception_hooks() -> None:
    """メインのスレッドとほかのスレッドの捕捉されない例外を記録してから、置き換える前のフックを呼ぶようにする。"""
    previous_main = sys.excepthook
    previous_thread = threading.excepthook

    def _log_main(
        kind: type[BaseException], error: BaseException, traceback: TracebackType | None
    ) -> None:
        """メインのスレッドの例外を記録し、前のフックを呼ぶ。"""
        _log_uncaught(kind, error, traceback, threading.current_thread().name)
        previous_main(kind, error, traceback)

    def _log_thread(args: threading.ExceptHookArgs) -> None:
        """ほかのスレッドの例外を記録し、前のフックを呼ぶ。"""
        name = args.thread.name if args.thread is not None else ""
        _log_uncaught(args.exc_type, args.exc_value, args.exc_traceback, name)
        previous_thread(args)

    sys.excepthook = _log_main
    threading.excepthook = _log_thread


def _log_to_stderr() -> None:
    """記録を標準エラーへ INFO で書き込むようにする。"""
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)


def _open_log_file(path: Path) -> ByteLimitedFileHandler:
    """上限を超えて残っていた今のファイルと古い世代を切り詰めてから、記録のファイルを開く。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    generations = [path.with_name(f"{path.name}.{number}") for number in range(1, LOG_BACKUP_COUNT + 1)]
    for generation in [path, *generations]:
        trim_log(generation, LOG_MAX_BYTES)
    return ByteLimitedFileHandler(
        path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
    )


def _tail_lines(path: Path, limit: int) -> bytes:
    """ファイルの全体を読み込まずに、末尾の上限以内にある完全な行だけを返却する。"""
    with path.open("rb") as log:
        # 境目が行の頭かを調べるため、直前の 1 バイトから読み込む
        log.seek(-(limit + 1), os.SEEK_END)
        head = log.read(1)
        tail = log.read(limit)
    # 境目が行の頭: 全て残す
    if head == b"\n":
        return tail
    # 境目が行の途中: 最初の改行までを除く（改行が無ければ何も残らない）
    return tail.partition(b"\n")[2]


def _log_uncaught(
    kind: type[BaseException], error: BaseException | None, traceback: TracebackType | None, thread_name: str
) -> None:
    """捕捉されない例外をスタックトレースつきで記録する。終了のための例外は記録しない。"""
    if issubclass(kind, _EXIT_EXCEPTIONS):
        return
    _logger.critical(
        "mindstella.server.uncaught_exception thread=%s",
        thread_name,
        exc_info=(kind, error if error is not None else kind(), traceback),
        extra={"thread_name": thread_name},
    )
