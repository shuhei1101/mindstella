"""MindStella の常駐サーバー・claude-balancer・tmux に、読み取りだけでつながるかを確認する。

Usage:
python3 docs/pr/827/反映作業/本物のclaude-balancerで取り込みの確認/疎通確認.py
"""

from __future__ import annotations

from http import HTTPStatus
import shutil
import sys

sys.dont_write_bytecode = True

from common import BALANCER_URL, MINDSTELLA_URL, request  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、失敗があれば 1 で終える。"""
    failed = False
    checks = (("MindStella の常駐サーバー", f"{MINDSTELLA_URL}/_admin/status"), ("claude-balancer", f"{BALANCER_URL}/accounts"))
    for name, url in checks:
        try:
            status, _body = request("GET", url)
        except RuntimeError as error:
            print(f"{name}: failed")
            print(f"GET {url}\n{error}")
            failed = True
            continue
        if status == HTTPStatus.OK:
            print(f"{name}: ok")
        else:
            print(f"{name}: failed")
            print(f"GET {url}\nHTTP {status}")
            failed = True
    # tmux（MindStella のセッションのペインを読む）
    if shutil.which("tmux") is None:
        print("tmux: failed")
        print("which tmux\nPATH に tmux がありません")
        failed = True
    else:
        print("tmux: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
