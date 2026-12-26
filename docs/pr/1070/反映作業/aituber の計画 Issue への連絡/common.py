"""aituber の計画 Issue への連絡の共通処理: コメントの本文と、適用済みかの判定を持つ。"""

from __future__ import annotations

import json
import subprocess
import sys
import time

REPO = "shuhei1101/aituber"
ISSUE = 1
TITLE = "タスク計画"
LABEL = "確認:task-planner"
SOURCE = "https://github.com/shuhei1101/mindstella/pull/1070"
HEADING = "## 「ローカルルール」の書き換えの着手の連絡"
BODY = f"""> from: planner
> to: task-planner

{HEADING}

mindstella で、ワークスペースの直下の `CLAUDE.md` の呼び名を「ローカルルール」から「ワークスペースルール」に変更した（{SOURCE} 。起点は https://github.com/shuhei1101/mindstella/issues/1069 ）。
aituber の配信元 `aituber-node-docs` にある「ローカルルール」を「ワークスペースルール」へ書き換える作業に着手できる。

対象のファイル（2026-12-26 の develop で確認）:

- `content/node-docs/shared/procedures/production-rules.md`
- `content/node-docs/shared/procedures/files.yml`（概要文とタグ `topic:ローカルルール`）
- `content/node-docs/shared/templates/feedback-reflection.mark.md`
- `content/node-docs/shared/templates/files.yml`（概要文）
- `content/node-docs/script-creation/procedures/layered-flow.mark.md`
- `content/node-docs/video-creation/feedback.yaml`
"""

# 1 回の gh の上限（秒）と、一時的な失敗の再試行の回数・間隔（秒）。合計がスクリプトの待ちの上限 300 秒に収まる
TIMEOUT_SEC = 20
ATTEMPTS = 3
INTERVAL_SEC = 2


class GhError(Exception):
    """gh の失敗。"""


def run_gh(*args: str, stdin: str | None = None, attempts: int = ATTEMPTS) -> str:
    """gh を実行して標準出力を返却する。attempts 回まで再試行し、失敗したらコマンドと stderr を持つ例外を送出する。"""
    reason = ""
    for attempt in range(attempts):
        if attempt:
            time.sleep(INTERVAL_SEC * attempt)
        try:
            done = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, timeout=TIMEOUT_SEC, check=False)
        except subprocess.TimeoutExpired:
            reason = f"{TIMEOUT_SEC} 秒で終わりませんでした"
            continue
        if done.returncode == 0:
            return done.stdout
        reason = done.stderr.strip()
    message = f"$ gh {' '.join(args)}\n{reason}"
    raise GhError(message)


def check_issue() -> None:
    """宛先が、open の計画 Issue であることを確認する。"""
    issue = json.loads(run_gh("api", f"repos/{REPO}/issues/{ISSUE}"))
    if issue["title"] != TITLE or issue["state"] != "open":
        message = f"{REPO}#{ISSUE} が open の「{TITLE}」ではありません: {issue['title']}（{issue['state']}）"
        raise GhError(message)
    run_gh("api", f"repos/{REPO}/labels/{LABEL.replace(':', '%3A')}")


def find_comment() -> str | None:
    """この作業が投稿したコメントの URL を返却する。無ければ None。"""
    pages = json.loads(run_gh("api", "--paginate", "--slurp", f"repos/{REPO}/issues/{ISSUE}/comments?per_page=100"))
    return next((one["html_url"] for page in pages for one in page if HEADING in one["body"] and SOURCE in one["body"]), None)


def has_label() -> bool:
    """計画 Issue に確認ラベルが付いているかを返却する。"""
    return any(one["name"] == LABEL for one in json.loads(run_gh("api", f"repos/{REPO}/issues/{ISSUE}/labels")))


def was_labeled_after_comment(url: str) -> bool:
    """コメントの投稿の後に確認ラベルを付けたかを返却する（task-planner が受け取って除去した後も真になる）。"""
    comment = json.loads(run_gh("api", f"repos/{REPO}/issues/comments/{url.rsplit('-', 1)[1]}"))
    pages = json.loads(run_gh("api", "--paginate", "--slurp", f"repos/{REPO}/issues/{ISSUE}/events?per_page=100"))
    return any(one["event"] == "labeled" and one["label"]["name"] == LABEL and one["created_at"] >= comment["created_at"] for page in pages for one in page)


def is_labeled(url: str) -> bool:
    """確認ラベルが付いているか、コメントの後に付けた記録があるかを返却する。"""
    return has_label() or was_labeled_after_comment(url)


def fail(step: str, error: Exception) -> int:
    """失敗の行と理由を出力し、終了コード 1 を返却する。"""
    print(f"{step}: failed")
    print(error, file=sys.stderr)
    return 1
