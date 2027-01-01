"""実際のセッションでの記録の確認の疎通確認: 常駐サーバー・変更の有無・claude-balancer・作成先を、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1161/反映作業/実際のセッションでの記録の確認/疎通確認.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable

sys.dont_write_bytecode = True

import common


def judge_server() -> str:
    """常駐サーバーのワークスペースの一覧を読み取れる。"""
    return f"{len(common.list_ids())} 件"


def judge_change() -> str:
    """稼働中の常駐サーバーが、変更を含む。"""
    if not common.has_change():
        raise LookupError("稼働中のプラグインが変更を含まない。先に「常駐サーバーの再起動」を実行する")
    return "変更を含む"


def judge_balancer() -> str:
    """MindStella へ貸せるアカウントがある。"""
    rows = common.request("GET", f"{common.BALANCER_URL}/accounts?client=mindstella&kind=long")["accounts"]
    count = sum(1 for row in rows if (row.get("lease") or {}).get("available") is True)
    if count == 0:
        raise LookupError("貸せるアカウントが無い")
    return f"貸せるアカウント {count} 件"


def judge_parent() -> str:
    """作成先の親のフォルダがある。"""
    if not common.FOLDER.parent.is_dir():
        raise NotADirectoryError(str(common.FOLDER.parent))
    return str(common.FOLDER.parent)


def main() -> int:
    """全ての判定を続けて実行する。"""
    checks: dict[str, Callable[[], str]] = {
        "常駐サーバー": judge_server,
        "稼働中のコード": judge_change,
        "claude-balancer": judge_balancer,
        "作成先": judge_parent,
    }
    failed = False
    for step, judge in checks.items():
        try:
            common.show(step, "ok", judge())
        except Exception as error:
            failed = True
            common.show(step, "failed", f"{type(error).__name__}: {error}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
