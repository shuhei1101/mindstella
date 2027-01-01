"""確認用のワークスペースの削除の疎通確認: 常駐サーバーと、作成の記録を、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1161/反映作業/確認用のワークスペースの削除/疎通確認.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
# 対象の場所と要求の処理は、作成する作業と共用する
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "実際のセッションでの記録の確認"))

import common


def main() -> int:
    """一覧の読み取りと、記録した ID の有無を確認する。"""
    try:
        ids = common.list_workspaces()
        common.show("常駐サーバー", "ok", f"{len(ids)} 件")
        record = common.read_record()
        workspace = common.find_workspace(record) if record else None
    except Exception as error:
        common.show("常駐サーバー", "failed", f"{type(error).__name__}: {error}")
        return 1
    if record is None:
        common.show("作成の記録", "failed", f"{common.RECORD} が無い")
        return 1
    common.show("作成の記録", "ok", f"{workspace['id'] if workspace else record.get('id') or 'ID の記録なし'}、一覧に{'ある' if workspace else '無い'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
