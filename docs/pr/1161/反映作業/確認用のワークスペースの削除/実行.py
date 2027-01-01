"""確認用のワークスペースの削除の実行: 記録した ID のセッションを停止し、ワークスペースとフォルダを削除する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/1161/反映作業/確認用のワークスペースの削除/実行.py [--dry-run]
"""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
# 対象の場所と要求の処理は、作成する作業と共用する
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "実際のセッションでの記録の確認"))

import common

# 停止の完了を待つ上限と、確認の間隔の秒数（停止は、応答の終わりと Claude Code の終了を待つ）
STOP_TIMEOUT_SEC = 300
POLL_SEC = 2

# 停止した後の status
ENDED = ("none", "stopped", "crashed", None)


def stop_session(workspace_id: str) -> bool:
    """セッションを停止し、終了するまで待つ。停止したら真、既に終了していれば偽。"""
    session = common.read_session(workspace_id)
    if session.get("status") in ENDED:
        return False

    def is_accepted() -> bool | None:
        """停止の要求が受け付けられているか、既に終了していれば真。"""
        return True if common.read_session(workspace_id).get("status") in (*ENDED, "stopping") else None

    url = f"{common.SERVER_URL}/workspaces/{workspace_id}/sessions/{session['session']}?force=true"
    common.write_once(is_accepted, lambda: bool(common.send("DELETE", url)))
    deadline = time.monotonic() + STOP_TIMEOUT_SEC
    while common.read_session(workspace_id).get("status") not in ENDED:
        if time.monotonic() > deadline:
            raise TimeoutError(f"{STOP_TIMEOUT_SEC} 秒で停止しない: {common.read_session(workspace_id).get('status')}")
        time.sleep(POLL_SEC)
    return True


def delete_workspace(record: dict[str, object], workspace_id: str) -> None:
    """ワークスペースをクローズしてから削除する。"""

    def is_closed() -> bool | None:
        """クローズ済みか、一覧に無ければ真。"""
        row = common.find_workspace(record)
        return True if row is None or row["closed"] else None

    def is_deleted() -> bool | None:
        """一覧に無ければ真。"""
        return True if common.find_workspace(record) is None else None

    url = f"{common.SERVER_URL}/workspaces/{workspace_id}"
    common.write_once(is_closed, lambda: bool(common.send("POST", f"{url}/close", {})))
    common.write_once(is_deleted, lambda: bool(common.send("DELETE", url)))


def main() -> int:
    """前提確認 → 計画 → 適用の順に実行する。"""
    # 前提確認
    args = sys.argv[1:]
    if args not in ([], ["--dry-run"]):
        common.show("前提確認", "failed", f"受け付けない引数: {args}")
        return 1
    record = common.read_record()
    if record is None:
        if args and not common.FOLDER.exists():
            common.show("前提確認", "missing", "作成の記録が無い。「実際のセッションでの記録の確認」で満たされる")
            return 0
        common.show("前提確認", "failed", f"{common.RECORD} が無い")
        return 1
    # 削除の対象が、この作業 PR で作成したワークスペースであることを確認する
    workspace = common.find_workspace(record)
    workspace_id = str(workspace["id"]) if workspace else str(record.get("id") or "ID の記録なし")
    if workspace and (common.FOLDER.name not in workspace_id or workspace_id in record["others"]):
        common.show("前提確認", "failed", f"この作業で作成した ID でない: {workspace_id}")
        return 1
    common.show("前提確認", "ok", workspace_id)

    # 計画
    exists = workspace is not None
    print(f"  停止と削除の対象: {workspace_id}（一覧に{'ある' if exists else '無い'}）、{common.FOLDER}")
    if args:
        common.show("ワークスペースの削除", "changed" if exists else "skipped")
        common.show("フォルダの削除", "changed" if common.FOLDER.exists() else "skipped")
        return 0

    # 適用
    step = "セッションの停止"
    try:
        common.show(step, "changed" if exists and stop_session(workspace_id) else "skipped")
        step = "ワークスペースの削除"
        if exists:
            delete_workspace(record, workspace_id)
        common.show(step, "changed" if exists else "skipped")
        step = "フォルダの削除"
        removed = common.FOLDER.exists()
        if removed:
            shutil.rmtree(common.FOLDER)
        common.show(step, "changed" if removed else "skipped")
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
