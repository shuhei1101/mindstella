"""NFR-66『CLAUDE.md の検索の時間』の非機能要件テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from integration.server.applied_claude_md_helpers import (
    CLAUDE_MD_PATH,
    commit_all,
    list_files,
    write_file,
)
from integration.server.http_helpers import http_request
from rule_file_helpers import LOCAL_RULE_FILE, WORKSPACE_RULE_FILE

if TYPE_CHECKING:
    from pathlib import Path

    from workspace_fixtures import CallTool, MakeWorkspace

# 一覧 1 回と本文 1 件の応答の時間の上限（秒）
LIMIT_SEC = 0.5

# 一覧と本文のそれぞれを要求する回数
TIMES = 20

# 適用される CLAUDE.md の件数と、直下を除くフォルダの数・フォルダごとの件数（直下の 2 件と合わせて 50 フォルダ・100 件）
FILES = 100
FOLDERS = 49
FILES_PER_FOLDER = 2

# 1 件の本文（約 50 KB）
BODY = "- 資料には出典を書く\n" * 1_600


def _write_rules(root: Path) -> None:
    """直下の CLAUDE.local.md が 49 フォルダの 98 件を取り込む構成を配置し、全てを Git で管理する。"""
    names = [f"rules/{folder}/{number}.md" for folder in range(FOLDERS) for number in range(FILES_PER_FOLDER)]
    for name in names:
        write_file(root / name, BODY)
    write_file(root / WORKSPACE_RULE_FILE, BODY)
    write_file(root / LOCAL_RULE_FILE, "".join(f"@{name}\n\n" for name in names) + BODY)
    commit_all(root)


def _measure(url: str, path: str) -> list[float]:
    """要求してから応答を受け取るまでの時間（秒）を、20 回計測する。"""
    elapsed: list[float] = []
    for _ in range(TIMES):
        started = time.perf_counter()
        result = http_request(url, path)
        elapsed.append(time.perf_counter() - started)
        assert result.status == 200, result.text
    return elapsed


def test_claude_md_search_time(make_workspace: MakeWorkspace, call_tool: CallTool) -> None:
    """適用される CLAUDE.md が 100 件でも、一覧と本文を 0.5 秒以内に返却する（正常系）。"""
    # 準備
    root = make_workspace()
    _write_rules(root)
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None, served.text
    url = str(served.data["url"])
    files = list_files(url)
    # 実行
    list_elapsed = _measure(url, CLAUDE_MD_PATH)
    body_elapsed = _measure(url, f"{CLAUDE_MD_PATH}/{files[-1]['id']}")
    # 検証
    assert len(files) == FILES
    assert all(file["git_tracked"] for file in files)
    assert max(list_elapsed) <= LIMIT_SEC, f"一覧の 20 回の時間（秒）: {[round(value, 3) for value in list_elapsed]}"
    assert max(body_elapsed) <= LIMIT_SEC, f"本文の 20 回の時間（秒）: {[round(value, 3) for value in body_elapsed]}"
