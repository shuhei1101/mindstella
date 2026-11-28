"""プレビューを外から確認する設定の結合テストの共通の部品。

受け取った引数を記録するフックのコマンドと記録を読み込む関数、空きポート。
"""

from __future__ import annotations

import shlex
import socket
import sys
import time
from pathlib import Path

# 記録を待つ上限秒数
HOOK_WAIT_SEC = 10

# 記録を再読み込みする間隔の秒数
HOOK_POLL_SEC = 0.05

# 記録が増えないことを確認するために待つ秒数
HOOK_SETTLE_SEC = 0.5

# 受け取った引数（先頭の記録先を除く）を 1 行にして、記録先へ追記する Python のコード
RECORD_CODE = (
    "import sys; "
    "open(sys.argv[1], 'a', encoding='utf-8').write(' '.join(sys.argv[2:]) + '\\n')"
)


def free_port() -> int:
    """127.0.0.1 の空きポートを 1 つ取って閉じ、その番号を返却する。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def recording_hook(record: Path) -> str:
    """末尾に追加された引数を 1 行ずつ record へ追記するフックのコマンドを、環境変数に入れる構造で返却する。"""
    return " ".join(
        shlex.quote(part) for part in (sys.executable, "-c", RECORD_CODE, str(record))
    )


def read_hook_lines(record: Path, *, count: int = 1) -> list[str]:
    """record に count 行以上が書き込まれるのを待ち、書き込まれた行を返却する。上限を過ぎても足りなければ今ある行を返却する。"""
    deadline = time.monotonic() + HOOK_WAIT_SEC
    lines: list[str] = []
    while time.monotonic() < deadline:
        if record.exists():
            lines = record.read_text(encoding="utf-8").splitlines()
            if len(lines) >= count:
                break
        time.sleep(HOOK_POLL_SEC)
    return lines


def read_settled_hook_lines(record: Path, *, count: int = 1) -> list[str]:
    """count 行が書き込まれた後も少し待ち、増えていないことを含めた行を返却する。"""
    read_hook_lines(record, count=count)
    time.sleep(HOOK_SETTLE_SEC)
    return record.read_text(encoding="utf-8").splitlines() if record.exists() else []
