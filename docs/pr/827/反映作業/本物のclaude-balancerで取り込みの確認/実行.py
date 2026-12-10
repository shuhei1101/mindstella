"""取り込みの行を CLAUDE.md の先頭に持つワークスペースを作り、本物の claude-balancer で借りたアカウントの MindStella のセッションを作成して、取り込んだファイルの合言葉を質問する。

Usage:
# 計画だけを出す
python3 docs/pr/827/反映作業/本物のclaude-balancerで取り込みの確認/実行.py --dry-run
# 適用する
python3 docs/pr/827/反映作業/本物のclaude-balancerで取り込みの確認/実行.py
"""

from __future__ import annotations

from http import HTTPStatus
import subprocess
import sys

sys.dont_write_bytecode = True

from common import (  # noqa: E402
    IMPORT_FILE,
    MARKER,
    MINDSTELLA_URL,
    QUESTION,
    WORKSPACE_DIR,
    WORKSPACE_ID_FILE,
    last_session,
    read_workspace_id,
    request,
)

# 取り込むファイルの本文
IMPORT_TEXT = f"# PR #827 の取り込みの確認\n\n合言葉: {MARKER}\n"


def main() -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    args = sys.argv[1:]
    # 前提確認: 引数は無しか --dry-run だけ
    if args not in ([], ["--dry-run"]):
        print("前提確認: failed")
        print(f"引数: {args}（無しか --dry-run だけを受け付けます）")
        return 1
    dry_run = args == ["--dry-run"]
    try:
        status, _body = request("GET", f"{MINDSTELLA_URL}/_admin/status")
    except RuntimeError as error:
        print("前提確認: failed")
        print(error)
        return 1
    if status != HTTPStatus.OK:
        print("前提確認: failed")
        print(f"GET {MINDSTELLA_URL}/_admin/status\nHTTP {status}")
        return 1
    print("前提確認: ok")

    # 計画: 取り込むファイル・ワークスペース・MindStella のセッション・質問
    import_ok = IMPORT_FILE.is_file() and IMPORT_FILE.read_text(encoding="utf-8") == IMPORT_TEXT
    if not import_ok:
        # 差分（まだ無いファイルは /dev/null から）
        before = "/dev/null" if not IMPORT_FILE.exists() else str(IMPORT_FILE)
        print(f"--- {before}\n+++ {IMPORT_FILE}")
        print("\n".join(f"+{line}" for line in IMPORT_TEXT.splitlines()))
    print(f"取り込むファイルの作成: {'skipped' if import_ok else 'changed'}")
    workspace_id = read_workspace_id()
    session = last_session(workspace_id) if workspace_id is not None else None
    running = session is not None and session.get("status") == "running"
    print(f"ワークスペースの作成（{WORKSPACE_DIR}、claude_md_imports: [{IMPORT_FILE}]）: {'skipped' if workspace_id is not None else 'changed'}")
    print(f"MindStella のセッションの作成: {'skipped' if running else 'changed'}")
    print("合言葉の質問: changed")
    if dry_run:
        return 0

    # 適用
    if not import_ok:
        IMPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
        IMPORT_FILE.write_text(IMPORT_TEXT, encoding="utf-8")
    if workspace_id is None:
        status, body = request("POST", f"{MINDSTELLA_URL}/workspaces", {"folder": str(WORKSPACE_DIR), "claude_md_imports": [str(IMPORT_FILE)]})
        if status not in (HTTPStatus.OK, HTTPStatus.CREATED):
            print("ワークスペースの作成: failed")
            print(f"POST {MINDSTELLA_URL}/workspaces\nHTTP {status} {body}")
            return 1
        workspace_id = str(body["id"])
        WORKSPACE_ID_FILE.write_text(workspace_id + "\n", encoding="utf-8")
    if not running:
        status, body = request("POST", f"{MINDSTELLA_URL}/workspaces/{workspace_id}/sessions", {"workspace_id": workspace_id})
        if status != HTTPStatus.CREATED:
            print("MindStella のセッションの作成: failed")
            print(f"POST {MINDSTELLA_URL}/workspaces/{workspace_id}/sessions\nHTTP {status} {body}")
            return 1
        session = last_session(workspace_id)
    pane = None if session is None else session.get("pane")
    if not isinstance(pane, str):
        print("合言葉の質問: failed")
        print(f"MindStella のセッションのペインがありません: {session}")
        return 1
    # 質問を入力する（回答の確認は確認のスクリプトがペインを読んで行う）
    sent = subprocess.run(["tmux", "send-keys", "-t", pane, "-l", QUESTION], capture_output=True, text=True, check=False)
    entered = subprocess.run(["tmux", "send-keys", "-t", pane, "Enter"], capture_output=True, text=True, check=False)
    if sent.returncode != 0 or entered.returncode != 0:
        print("合言葉の質問: failed")
        print(f"tmux send-keys -t {pane}\n{sent.stderr}{entered.stderr}")
        return 1
    print(f"ワークスペース: {workspace_id}（ペイン {pane}）")
    print("合言葉の質問: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
