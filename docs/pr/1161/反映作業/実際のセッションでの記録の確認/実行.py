"""実際のセッションでの記録の確認の実行: 確認用のワークスペースと MindStella のセッションを作成する。

起動メッセージは常駐サーバーが入力するため、セッションは自動で 1 回応答する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/1161/反映作業/実際のセッションでの記録の確認/実行.py [--dry-run]
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def create_workspace(record: dict[str, object]) -> tuple[dict[str, object], bool]:
    """確認用のワークスペースを作成し、ID と URL を加えた記録と、作成の要求を送信したかを返却する。"""
    body = {"folder": str(common.FOLDER), **common.CREATE_OPTIONS}
    row, changed = common.write_once(
        lambda: common.find_workspace(record),
        lambda: common.send("POST", f"{common.SERVER_URL}/workspaces", body),
    )
    record = {**record, "id": row["id"], "url": row["url"]}
    common.write_record(record)
    return record, changed


def create_session(workspace_id: str) -> tuple[str, bool]:
    """MindStella のセッションを作成し、ID と、作成の要求を送信したかを返却する。"""

    def find_running() -> str | None:
        """起動済みのセッションの ID を返却する。無ければ None。"""
        session = common.read_session(workspace_id)
        return str(session["session"]) if session.get("status") == "running" else None

    url = f"{common.SERVER_URL}/workspaces/{workspace_id}/sessions"
    return common.write_once(find_running, lambda: str(common.send("POST", url, {}, timeout=common.CREATE_TIMEOUT_SEC)["session"]))


def main() -> int:
    """前提確認 → 計画 → 適用の順に実行する。"""
    # 前提確認
    args = sys.argv[1:]
    if args not in ([], ["--dry-run"]):
        common.show("前提確認", "failed", f"受け付けない引数: {args}")
        return 1
    record = common.read_record()
    if record is None and common.FOLDER.exists():
        common.show("前提確認", "failed", f"{common.FOLDER} があるが、この作業の記録が無い")
        return 1
    if common.has_change():
        common.show("前提確認", "ok")
    elif args:
        common.show("前提確認", "missing", "稼働中のコードが変更を含まない。「常駐サーバーの再起動」で満たされる")
    else:
        common.show("前提確認", "failed", "稼働中のコードが変更を含まない")
        return 1

    # 計画
    workspaces = common.list_workspaces()
    # 記録したワークスペースが削除済み: 新規に作成する
    if record is not None and record.get("id") and record["id"] not in workspaces:
        record = None
    if record is not None and record.get("session"):
        common.show("ワークスペースの作成", "skipped", record["id"])
        common.show("セッションの作成", "skipped", record["session"])
        return 0
    print(f"  作成するフォルダ: {common.FOLDER}")
    print(f"  送信する要求: POST {common.SERVER_URL}/workspaces、POST {common.SERVER_URL}/workspaces/{{id}}/sessions")
    if args:
        created = record is not None and common.find_workspace(record) is not None
        common.show("ワークスペースの作成", "skipped" if created else "changed")
        common.show("セッションの作成", "changed")
        return 0

    # 適用
    step = "ワークスペースの作成"
    try:
        # 途中で失敗しても、再実行と後の削除で対象を特定できるように、作成の前の ID の一覧を先に記録する
        if record is None:
            record = {"others": sorted(workspaces)}
            common.write_record(record)
        common.FOLDER.mkdir(parents=True, exist_ok=True)
        record, changed = create_workspace(record)
        common.show(step, "changed" if changed else "skipped", record["id"])
        step = "セッションの作成"
        session, changed = create_session(str(record["id"]))
        common.write_record({**record, "session": session})
        common.show(step, "changed" if changed else "skipped", session)
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
