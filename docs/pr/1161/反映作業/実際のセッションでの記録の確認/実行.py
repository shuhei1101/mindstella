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
    if record is not None and record.get("session"):
        common.show("ワークスペースの作成", "skipped", record["id"])
        common.show("セッションの作成", "skipped", record["session"])
        return 0
    print(f"  作成するフォルダ: {common.FOLDER}")
    print(f"  送信する要求: POST {common.SERVER_URL}/workspaces、POST {common.SERVER_URL}/workspaces/{{id}}/sessions")
    if args:
        common.show("ワークスペースの作成", "changed" if record is None else "skipped")
        common.show("セッションの作成", "changed")
        return 0

    # 適用
    step = "ワークスペースの作成"
    try:
        if record is None:
            others = common.list_ids()
            common.FOLDER.mkdir(parents=True)
            created = common.request("POST", f"{common.SERVER_URL}/workspaces", {"folder": str(common.FOLDER), **common.CREATE_OPTIONS})
            record = {"id": created["id"], "url": created["url"], "others": others}
            common.write_record(record)
            common.show(step, "changed", record["id"])
        else:
            common.show(step, "skipped", record["id"])
        step = "セッションの作成"
        session = common.request("POST", f"{common.SERVER_URL}/workspaces/{record['id']}/sessions", {}, timeout=common.CREATE_TIMEOUT_SEC)
        common.write_record({**record, "session": session["session"]})
        common.show(step, "changed", session["session"])
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
