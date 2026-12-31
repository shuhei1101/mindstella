"""port_helpers.py（テスト用のサーバーのポートの確保と、待ち受けているプロセスの照合）の単体テスト。"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

import port_helpers

# port_helpers.py があるフォルダ
TESTS_DIR = Path(port_helpers.__file__).resolve().parent

# 5 個のポートを確保して 1 行に出し、標準入力が閉じるまでロックを持ち続けるスクリプト
HOLDING_CODE = (
    "import sys, port_helpers; "
    "print(*[port_helpers.free_port() for _ in range(5)], flush=True); "
    "sys.stdin.read()"
)

# 決めた 1 つの番号だけを範囲にして、ポートを確保できるかを出すスクリプト
SINGLE_PORT_CODE = (
    "import pathlib, sys, port_helpers; "
    "port_helpers.TEST_PORT_BASE = int(sys.argv[1]); "
    "port_helpers.EPHEMERAL_RANGE_FILE = pathlib.Path(sys.argv[2]); "
    "print(port_helpers.free_port())"
)


def _spawn_holder() -> subprocess.Popen[str]:
    """ポートを確保したまま待つ、独立したプロセスを起動する。"""
    return subprocess.Popen(
        [sys.executable, "-c", HOLDING_CODE],
        cwd=TESTS_DIR,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def _read_ports(process: subprocess.Popen[str]) -> list[int]:
    """起動したプロセスが確保したポートを読み込む。"""
    assert process.stdout is not None
    return [int(value) for value in cast("str", process.stdout.readline()).split()]


def _acquire_only(port: int, range_file: Path) -> subprocess.CompletedProcess[str]:
    """独立したプロセスで、port だけを範囲にしてポートを確保する。"""
    range_file.write_text(f"{port + 1}\t60999\n", encoding="ascii")
    return subprocess.run(
        [sys.executable, "-c", SINGLE_PORT_CODE, str(port), str(range_file)],
        cwd=TESTS_DIR,
        capture_output=True,
        text=True,
        check=False,
    )


def test_free_port_when_processes_run_together() -> None:
    """同時に動く独立したプロセスは、待ち受ける前でも同じポートを選ばない（正常系）。"""
    # 準備
    holders = [_spawn_holder(), _spawn_holder(), _spawn_holder()]
    # 実行
    ports = [port for holder in holders for port in _read_ports(holder)]
    outputs = [holder.communicate("") for holder in holders]
    # 検証
    assert len(outputs) == 3
    assert len(set(ports)) == 15


def test_free_port_when_holder_killed(tmp_path: Path) -> None:
    """確保したプロセスが生きている間は選ばず、SIGKILL で終わった後は選ぶ（正常系）。"""
    # 準備
    holder = _spawn_holder()
    port = _read_ports(holder)[0]
    # 実行
    while_held = _acquire_only(port, tmp_path / "range")
    holder.kill()
    holder.communicate()
    after_killed = _acquire_only(port, tmp_path / "range")
    # 検証
    assert while_held.returncode == 1
    assert "空きが無い" in while_held.stderr
    assert after_killed.stdout.strip() == str(port)


def test_unaccepted_port() -> None:
    """接続が拒否も受理もされず、抜けた後は拒否される（正常系）。"""
    # 実行
    with port_helpers.unaccepted_port() as port, pytest.raises(TimeoutError):
        socket.create_connection((port_helpers.LISTEN_HOST, port), timeout=0.3)
    # 検証
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection((port_helpers.LISTEN_HOST, port), timeout=5)


def test_listener_pids() -> None:
    """待ち受けているソケットを持つプロセスを返却し、待ち受けていないポートでは空にする（正常系）。"""
    # 準備
    port = port_helpers.free_port()
    before = port_helpers.listener_pids(port)
    # 実行
    with socket.create_server((port_helpers.LISTEN_HOST, port)):
        listening = port_helpers.listener_pids(port)
    # 検証
    assert before == set()
    assert listening == {os.getpid()}
