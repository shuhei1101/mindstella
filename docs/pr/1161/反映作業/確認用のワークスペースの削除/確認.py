"""確認用のワークスペースの削除の確認: 確認用の ID とフォルダが無く、ほかの ID が残っていることを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1161/反映作業/確認用のワークスペースの削除/確認.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
# 対象の場所と要求の処理は、作成する作業と共用する
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "実際のセッションでの記録の確認"))

import common


def main() -> int:
    """一覧・フォルダ・ほかの ID を確認する。"""
    try:
        ids = common.list_workspaces()
        common.show("一覧の読み取り", "ok", f"{len(ids)} 件")
        record = common.read_record()
        workspace = common.find_workspace(record) if record else None
    except Exception as error:
        common.show("一覧の読み取り", "failed", f"{type(error).__name__}: {error}")
        return 1
    gone = not common.FOLDER.exists()
    common.show("確認用のフォルダ", "ok" if gone else "failed", f"{common.FOLDER} は{'無い' if gone else 'ある'}")
    if record is None:
        common.show("確認用のワークスペース", "failed", f"{common.RECORD} が無い")
        return 1
    deleted = workspace is None
    common.show("確認用のワークスペース", "ok" if deleted else "failed", f"{workspace['id'] if workspace else record.get('id') or 'ID の記録なし'} は一覧に{'無い' if deleted else 'ある'}")
    # 確認の間に利用者が追加したワークスペースは、判定に影響させない
    lost = sorted(set(record["others"]) - set(ids))
    common.show("ほかのワークスペース", "ok" if not lost else "failed", f"作成の前の {len(record['others'])} 件のうち、無くなった ID: {lost}")
    return 0 if gone and deleted and not lost else 1


if __name__ == "__main__":
    sys.exit(main())
