"""NFR-26『記録の更新とスレッドの操作の時間』の非機能要件テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest
import yaml

from json_values import as_dicts

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from workspace_fixtures import (
        CallTool,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        WriteThreads,
    )

# 実例と同じ件数（資料・検討事項・用語・スレッド）
DOC_COUNT = 136
DECISION_COUNT = 392
TERM_COUNT = 162
THREAD_COUNT = 787

# 項目ごとに持たせる変更履歴の回数
HISTORY_DEPTH = 3

# 1 回の操作の上限（秒）
LIMIT_SEC = 1.0

# 変更履歴の日時
HISTORY_AT = "2026-10-01T00:00:00+00:00"

# 1 回の呼び出しで指定できる件数の上限と、その件数の 1 回の操作の上限（秒）
MAX_ITEMS = 100
MULTIPLE_LIMIT_SEC = 2.0

# 測るツール
TOOLS = ("adopt", "thread", "update_thread", "set_thread_status", "reply")

# 件ごとの結果のうち、測る処理を実行したときだけ空でないキー（`thread` は既読にした書き込み、スレッドの書き込みは取り込んだ書き込み）
PROCESSED_KEYS = {
    "adopt": "adopted",
    "thread": "posts",
    "update_thread": "taken",
    "set_thread_status": "taken",
    "reply": "taken",
}

# 測る前の呼び出しを適用する、測る呼び出しと別の項目・スレッドの番号
WARMUP_NUMBER = MAX_ITEMS + 1


def _arguments(tool: str, numbers: Iterable[int]) -> dict[str, object]:
    """ツールの引数を、番号ごとに 1 件ずつ指定して返す（番号は作ったワークスペースの ID のもの）。"""
    ids = [f"TH-{number}" for number in numbers]
    arguments: dict[str, dict[str, object]] = {
        "adopt": {"items": [{"id": item_id.replace("TH", "D"), "key": "B"} for item_id in ids]},
        "thread": {"ids": ids},
        "update_thread": {"items": [{"id": item_id, "summary": "検討事項の確認", "take": True} for item_id in ids]},
        "set_thread_status": {
            "items": [
                {"id": item_id, "status": "closed", "reason": "了解を受けた", "take": True}
                for item_id in ids
            ]
        },
        "reply": {
            "items": [{"id": item_id, "body": "案 B に変えました", "summary": "検討事項の確認"} for item_id in ids]
        },
    }
    return arguments[tool]


# PyYAML が libyaml を持たない環境では、Python の実装で読み書きするため上限を超える
pytestmark = pytest.mark.skipif(not hasattr(yaml, "CSafeLoader"), reason="PyYAML が libyaml を持たない")


def _history() -> list[dict[str, object]]:
    """変更履歴を HISTORY_DEPTH 回分返す（新しい順）。"""
    return [
        {"seq": seq, "at": HISTORY_AT, "by": "ai", "before": {"title": f"前のタイトル {seq}"}}
        for seq in range(HISTORY_DEPTH, 0, -1)
    ]


def _make_large_workspace(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    *,
    ai_read: bool,
) -> Path:
    """実例と同じ件数の項目とスレッドを持ち、項目ごとに変更履歴を持つワークスペースを作る。利用者の書き込みは取り込んでおらず、AI の既読は ai_read にする。"""
    options = [{"key": "A", "content": "案 A", "adopted": True}, {"key": "B", "content": "案 B", "adopted": False}]
    items = [
        *(make_item(f"A-{n}", history=_history(), seq=HISTORY_DEPTH) for n in range(1, DOC_COUNT + 1)),
        *(
            make_item(f"D-{n}", status="決定済み", options=options, history=_history(), seq=HISTORY_DEPTH)
            for n in range(1, DECISION_COUNT + 1)
        ),
        *(make_item(f"G-{n}", history=_history(), seq=HISTORY_DEPTH) for n in range(1, TERM_COUNT + 1)),
    ]
    root = make_workspace(*items)
    threads = [
        make_thread(
            f"TH-{n}",
            make_post(f"TH-{n}-1", body="この案でよいか", read=ai_read, taken=None),
            make_post(f"TH-{n}-2", author="ai", body="案 A で記録しました"),
            target=f"D-{(n - 1) % DECISION_COUNT + 1}",
        )
        for n in range(1, THREAD_COUNT + 1)
    ]
    write_threads(root, *threads)
    return root


@pytest.mark.parametrize("tool", TOOLS)
def test_record_operation_time(
    tool: str,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """記録が数百件のワークスペースで、1 件の操作を 1 秒以下で終える（正常系）。"""
    # 準備
    # `thread` は未読の書き込みを既読にする処理を、ほかは既読の書き込みを取り込む処理を測る
    root = _make_large_workspace(
        make_workspace, make_item, make_post, make_thread, write_threads, ai_read=tool != "thread"
    )
    warmup = call_tool(tool, workspace=str(root), **_arguments(tool, [WARMUP_NUMBER]))
    assert warmup.is_error is False, warmup.text
    arguments = _arguments(tool, [1])
    # 実行
    started = time.perf_counter()
    result = call_tool(tool, workspace=str(root), **arguments)
    elapsed = time.perf_counter() - started
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    items = as_dicts(result.data["items"])
    assert [item["error"] for item in items] == [None]
    assert all(item[PROCESSED_KEYS[tool]] for item in items)
    assert elapsed <= LIMIT_SEC, f"{tool} が {elapsed:.3f} 秒かかった"


@pytest.mark.parametrize("tool", TOOLS)
def test_record_operation_time_when_multiple_items(
    tool: str,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """記録が数百件のワークスペースで、100 件を指定した 1 回の操作を 2 秒以下で終える（正常系）。"""
    # 準備
    # `thread` は未読の書き込みを既読にする処理を、ほかは既読の書き込みを取り込む処理を測る
    root = _make_large_workspace(
        make_workspace, make_item, make_post, make_thread, write_threads, ai_read=tool != "thread"
    )
    warmup = call_tool(tool, workspace=str(root), **_arguments(tool, [WARMUP_NUMBER]))
    assert warmup.is_error is False, warmup.text
    arguments = _arguments(tool, range(1, MAX_ITEMS + 1))
    # 実行
    started = time.perf_counter()
    result = call_tool(tool, workspace=str(root), **arguments)
    elapsed = time.perf_counter() - started
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    items = as_dicts(result.data["items"])
    assert [item["error"] for item in items] == [None] * MAX_ITEMS
    assert all(item[PROCESSED_KEYS[tool]] for item in items)
    assert elapsed <= MULTIPLE_LIMIT_SEC, f"{tool} が {elapsed:.3f} 秒かかった"
