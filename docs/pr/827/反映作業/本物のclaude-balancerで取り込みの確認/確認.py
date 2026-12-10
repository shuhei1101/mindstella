"""MindStella のセッションが起動中で、ペインに承認のダイアログが無く、取り込んだファイルの合言葉を回答したかを観測する。

Usage:
python3 docs/pr/827/反映作業/本物のclaude-balancerで取り込みの確認/確認.py
"""

from __future__ import annotations

import sys
import time

sys.dont_write_bytecode = True

from common import DIALOG_WORDS, MARKER, QUESTION, last_session, read_workspace_id, tmux_capture  # noqa: E402

# 回答を待つ上限（秒）と読み直す間隔（秒）。自分の処理の完了を待つだけの待ちで、1 回の応答の実測（数十秒）の 10 倍に近い上限にする
ANSWER_TIMEOUT_SEC = 300
POLL_SEC = 5


def main() -> int:
    """観測した値を出し、全て満たせば 0、満たさなければ 1 で終える。"""
    workspace_id = read_workspace_id()
    if workspace_id is None:
        print("ワークスペース: failed")
        print("実行のスクリプトが記録したワークスペースの ID がありません")
        return 1
    session = last_session(workspace_id)
    status = None if session is None else session.get("status")
    pane = None if session is None else session.get("pane")
    print(f"MindStella のセッションの状態: {'ok' if status == 'running' else 'failed'}（{status}）")
    if status != "running" or not isinstance(pane, str):
        return 1
    # 回答が出るまでペインを読み直す（質問の行より後ろに合言葉が出たら回答とみなす）
    deadline = time.monotonic() + ANSWER_TIMEOUT_SEC
    screen = tmux_capture(pane)
    while MARKER not in screen.split(QUESTION)[-1] and time.monotonic() < deadline:
        time.sleep(POLL_SEC)
        screen = tmux_capture(pane)
    dialog = [word for word in DIALOG_WORDS if word in screen]
    answered = MARKER in screen.split(QUESTION)[-1]
    print(f"承認のダイアログ: {'failed' if dialog else 'ok'}{'（' + '・'.join(dialog) + '）' if dialog else ''}")
    print(f"合言葉の回答: {'ok' if answered else 'failed'}")
    if dialog or not answered:
        print(f"tmux capture-pane -t {pane} の末尾:\n" + "\n".join(screen.splitlines()[-30:]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
