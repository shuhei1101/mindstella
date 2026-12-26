"""aituber の計画 Issue への連絡の実行: 着手できる旨をコメントし、確認:task-planner を付ける。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 "docs/pr/1070/反映作業/aituber の計画 Issue への連絡/実行.py" [--dry-run]
"""

from __future__ import annotations

import json
import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    if sys.argv[1:] not in ([], ["--dry-run"]):
        return common.fail("前提確認", ValueError(f"受け付けない引数です: {' '.join(sys.argv[1:])}"))
    dry_run = bool(sys.argv[1:])
    step = "前提確認"
    try:
        common.check_issue()
        print("前提確認: ok")

        # 計画: 書き込みごとに適用済みかを判定する
        step = "コメントの投稿"
        url = common.find_comment()
        labeled = url is not None and common.is_labeled(url)
        if url is None:
            print(f"投稿するコメント（{common.REPO}#{common.ISSUE}）:")
            print(common.BODY)
        if dry_run:
            print(f"コメントの投稿: {'changed' if url is None else 'skipped'}")
            print(f"確認ラベルの付与: {'skipped' if labeled else 'changed'}")
            return 0

        # 適用: 投稿は、失敗しても重複を避けるため再試行しない（再実行で適用済みかを再判定する）
        if url is None:
            url = json.loads(common.run_gh("api", f"repos/{common.REPO}/issues/{common.ISSUE}/comments", "--input", "-", stdin=json.dumps({"body": common.BODY}), attempts=1))["html_url"]
            print(f"コメントの投稿: changed（{url}）")
        else:
            print(f"コメントの投稿: skipped（{url}）")
        step = "確認ラベルの付与"
        if labeled:
            print("確認ラベルの付与: skipped")
        else:
            common.run_gh("api", f"repos/{common.REPO}/issues/{common.ISSUE}/labels", "--input", "-", stdin=json.dumps({"labels": [common.LABEL]}))
            print("確認ラベルの付与: changed")
    except common.GhError as error:
        return common.fail(step, error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
