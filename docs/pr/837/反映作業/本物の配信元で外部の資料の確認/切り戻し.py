"""本物の配信元で外部の資料の確認: 実行が途中で止まって残った確認の行・ワークスペース・配信元の行・一時のフォルダを削除する。"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import shutil  # noqa: E402

import common  # noqa: E402

# 確認の行を削除する直コミットのメッセージ
REMOVE_MESSAGE = "docs: MindStella #837 の外部の資料の確認の行を削除する"


def main() -> int:
    """残っているものだけを戻し、手順ごとに 1 行を出す。"""
    project_index = common.import_modules()
    failed = False
    # 配信元の文書の確認の行
    body = common.read_body(project_index)
    if common.MARK_LINE in body:
        refused = common.write_body(project_index, common.without_mark(body), REMOVE_MESSAGE, dry_run=False)
        print(f"確認の行の削除: {'changed' if refused is None else 'failed'}")
        if refused is not None:
            print(refused)
            failed = True
    else:
        print("確認の行の削除: skipped")
    # 確認用のワークスペースを配信元として登録した行
    workspace_id = None
    if common.WORKSPACE.exists():
        sys.path.insert(0, str(common.SCRIPTS_DIR))
        from workspaces import workspace_id_of

        workspace_id = workspace_id_of(common.WORKSPACE)
    if workspace_id is not None and project_index.delete_source(common.pi_port(), workspace_id):
        print("配信元の行の削除: changed")
    else:
        print("配信元の行の削除: skipped")
    # 確認用のワークスペースと一時のフォルダ
    for path in (common.WORKSPACE, common.STATE_DIR):
        if path.exists():
            shutil.rmtree(path)
            print(f"{path} の削除: changed")
        else:
            print(f"{path} の削除: skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
