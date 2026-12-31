"""テスト用のサーバーが使用するポートの確保と、待ち受けているプロセスの照合。

同じ端末の全ての pytest のプロセス（独立した実行・並列のワーカー・別の worktree）が、ポートごとのロックファイルを共有し、
使用中のポートを重複して選択しない。
"""

from __future__ import annotations

import fcntl
import os
import socket
import threading
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Generator

# テスト用のサーバーが待ち受けるホスト
LISTEN_HOST = "127.0.0.1"

# 確保する範囲の始まり。終わりは OS の一時ポートの範囲（プレビューの配信などが使用する）の手前
TEST_PORT_BASE = 20000

# OS の一時ポートの範囲の下限と上限を持つファイル
EPHEMERAL_RANGE_FILE = Path("/proc/sys/net/ipv4/ip_local_port_range")

# ポートごとのロックファイルを配置する、端末で共通のフォルダ（TMPDIR が異なる実行の間でも共有する）
LOCK_DIR = Path(f"/tmp/mindstella-test-ports-{os.getuid()}")

# 1 つのプロセスがロックを持つポートの数の目安。超えたら、確保した順に空いている番号を再利用する
MAX_HELD_PORTS = 100

# 待ち行列に入らない接続と判定するまでの秒数（この端末の中の接続は 1 ミリ秒ほどで終わる）
QUEUE_PROBE_SEC = 0.3

# 試し始める位置をプロセスごとにずらす間隔
START_STEP = 101

# /proc/net/tcp の、待ち受けている状態
_TCP_LISTEN = "0A"

# /proc/net/tcp の列の位置（自分のアドレス・状態・ソケットの inode）
_TCP_LOCAL_INDEX = 1
_TCP_STATE_INDEX = 3
_TCP_INODE_INDEX = 9


class _PortPool:
    """このプロセスがロックを持つポート。ロックはプロセスが終わるまで持ち、異常終了しても OS が解放する。"""

    def __init__(self) -> None:
        """ロックを 1 つも持たない状態で始める。"""
        self._guard = threading.Lock()
        # 確保した順のポート。先頭が最も前に返却した番号
        self._held: deque[int] = deque()
        # ロックを持つファイル記述子（閉じるとロックが解放されるため、持ち続ける）
        self._descriptors: dict[int, int] = {}

    def take(self) -> int:
        """空いているポートを 1 つ返却する。"""
        with self._guard:
            # 目安まで持っていれば再利用を先に試み、足りなければ新規に確保する
            attempts = (self._reuse, self._acquire) if len(self._held) >= MAX_HELD_PORTS else (self._acquire, self._reuse)
            for attempt in attempts:
                port = attempt()
                if port is not None:
                    self._held.append(port)
                    return port
        msg = f"{TEST_PORT_BASE} 以上のテスト用のポートに空きが無い（ロック: {LOCK_DIR}）"
        raise AssertionError(msg)

    def _acquire(self) -> int | None:
        """ほかのプロセスがロックを持たず、bind もできるポートのロックを取る。無ければ None。"""
        LOCK_DIR.mkdir(exist_ok=True)
        end = int(EPHEMERAL_RANGE_FILE.read_text(encoding="ascii").split()[0])
        size = max(end - TEST_PORT_BASE, 0)
        start = os.getpid() * START_STEP
        for offset in range(size):
            port = TEST_PORT_BASE + (start + offset) % size
            # 自分がロックを持つ番号は、別の記述子で開き直すと自分と競合するため試さない
            if port in self._descriptors:
                continue
            # 開いた記述子は子プロセスへ引き継がれない
            descriptor = os.open(LOCK_DIR / f"{port}.lock", os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                # ほかの pytest が確保している
                os.close(descriptor)
                continue
            # ロックを使用しないプロセスが待ち受けている
            if not _can_bind(port):
                os.close(descriptor)
                continue
            self._descriptors[port] = descriptor
            return port
        return None

    def _reuse(self) -> int | None:
        """自分がロックを持つ番号のうち、最も前に返却した、bind できるものを取り出す。無ければ None。"""
        for port in list(self._held):
            if _can_bind(port):
                self._held.remove(port)
                return port
        return None


_pool = _PortPool()


def free_port() -> int:
    """`127.0.0.1` の空きポートを、同じ端末のほかの pytest のプロセスと重ならないように 1 つ選んで返却する。"""
    return _pool.take()


def _can_bind(port: int) -> bool:
    """`127.0.0.1` のそのポートに bind できるかを返却する。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((LISTEN_HOST, port))
        except OSError:
            return False
    return True


def listener_pids(port: int) -> set[int]:
    """`127.0.0.1` のそのポートで待ち受けているソケットを持つ、参照できるプロセスの PID を返却する（Linux の /proc）。"""
    inodes = _listening_inodes(port)
    return {
        int(process.name)
        for process in Path("/proc").iterdir()
        if process.name.isdigit() and inodes & _socket_inodes(process)
    }


def _listening_inodes(port: int) -> set[str]:
    """そのポートで待ち受けている IPv4 のソケットの inode を返却する。"""
    suffix = f":{port:04X}"
    rows = [line.split() for line in Path("/proc/net/tcp").read_text(encoding="ascii").splitlines()[1:]]
    return {
        row[_TCP_INODE_INDEX]
        for row in rows
        if row[_TCP_LOCAL_INDEX].endswith(suffix) and row[_TCP_STATE_INDEX] == _TCP_LISTEN
    }


def _socket_inodes(process: Path) -> set[str]:
    """プロセスが開いているソケットの inode を返却する。参照できないか終わっていれば空。"""
    inodes: set[str] = set()
    try:
        for descriptor in (process / "fd").iterdir():
            inodes.add(_socket_inode(descriptor))
    except OSError:
        # 別の利用者のプロセスか、参照する間に終わったプロセス
        return set()
    return inodes


def _socket_inode(descriptor: Path) -> str:
    """ファイル記述子が指すソケットの inode を返却する。ソケットでないか、閉じていれば空。"""
    try:
        target = os.readlink(descriptor)
    except OSError:
        return ""
    return target.removeprefix("socket:[").removesuffix("]") if target.startswith("socket:[") else ""


@contextmanager
def unaccepted_port() -> Generator[int]:
    """接続を拒否も受理もしないポートを返却する。待ち行列を埋めた待ち受けで、抜けるときに閉じる。"""
    listener = socket.socket()
    waiting: list[socket.socket] = []
    try:
        listener.bind((LISTEN_HOST, 0))
        listener.listen(0)
        address = cast("tuple[str, int]", listener.getsockname())
        # 受理されない接続が出るまで 1 件ずつ待ち行列に入れる（同時に始めると、待ち行列の上限を超えて受理される）
        while _is_accepted(address, waiting):
            pass
        yield address[1]
    finally:
        for client in (*waiting, listener):
            client.close()


def _is_accepted(address: tuple[str, int], waiting: list[socket.socket]) -> bool:
    """1 件接続して `waiting` に追加し、待ち行列に入ったかを返却する。"""
    client = socket.socket()
    waiting.append(client)
    client.settimeout(QUEUE_PROBE_SEC)
    try:
        client.connect(address)
    except TimeoutError:
        return False
    return True
