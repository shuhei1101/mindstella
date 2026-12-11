"""案の選択の一言を、送信済みはその検討事項へのスレッドの書き込みに、レビュー中はその検討事項への新規スレッドの書き込みに移して削除する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

import yaml

# ワークスペースの直下の記録のフォルダ
RECORD_DIR = ".mindstella"

# 記録のフォルダの中の書き換えるファイル（この並びで変えたファイルを返却する）
_DECISIONS_FILE = "decisions.yaml"
_THREADS_FILE = "threads.yaml"
_COMMENTS_FILE = "comments.yaml"

# スレッドの ID の連番を取り出す構造（このバージョンの形式を自分で持つため threads.py を読まない）
_THREAD_ID_PATTERN = re.compile(r"^TH-([0-9]+)$")


def migrate(root: Path) -> list[str]:
    """一言を持つ利用者の選択とレビュー中の案の選択の本文をスレッドの書き込みへ移し、変えたファイルを返却する。"""
    records = root / RECORD_DIR
    paths = {name: records / name for name in (_DECISIONS_FILE, _THREADS_FILE, _COMMENTS_FILE)}
    # 全てのファイルを読み込み終えてから書き込む（どれかが読み込めなければ、どれも書き換えない）
    loaded = {name: _load(path) if path.is_file() else None for name, path in paths.items()}
    writes: dict[str, Any] = {}
    noted = _noted_decisions(loaded[_DECISIONS_FILE])
    # 一言を持つ利用者の選択がある: スレッドを追加し、利用者の選択から一言を削除する
    if noted:
        threads = loaded[_THREADS_FILE] if isinstance(loaded[_THREADS_FILE], dict) else {"items": []}
        writes[_DECISIONS_FILE] = _without_notes(loaded[_DECISIONS_FILE])
        writes[_THREADS_FILE] = _with_note_threads(threads, noted)
    comments = _with_split_choices(loaded[_COMMENTS_FILE])
    # 本文を持つレビュー中の案の選択がある: 新規スレッドの書き込みに分ける
    if comments is not None:
        writes[_COMMENTS_FILE] = comments
    for name, data in writes.items():
        _replace(paths[name], yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    return [f"{RECORD_DIR}/{name}" for name in (_DECISIONS_FILE, _THREADS_FILE, _COMMENTS_FILE) if name in writes]


def _noted_decisions(decisions: Any) -> list[dict[str, Any]]:
    """`user_choice.note` を持つ検討事項を並びの順に返却する。"""
    # 検討事項が無い・並びを持たない: 該当なし
    if not isinstance(decisions, dict) or not isinstance(decisions.get("items"), list):
        return []
    return [
        item
        for item in decisions["items"]
        if isinstance(item, dict) and isinstance(item.get("user_choice"), dict) and item["user_choice"].get("note") is not None
    ]


def _without_notes(decisions: dict[str, Any]) -> dict[str, Any]:
    """利用者の選択から `note` を削除した検討事項の並びを返却する（`updated` と変更履歴は変えない）。"""
    items = []
    for item in decisions["items"]:
        choice = item.get("user_choice") if isinstance(item, dict) else None
        # 一言を持つ利用者の選択だけを書き換える
        if isinstance(choice, dict) and "note" in choice:
            item = {**item, "user_choice": {key: value for key, value in choice.items() if key != "note"}}
        items.append(item)
    return {**decisions, "items": items}


def _with_note_threads(threads: dict[str, Any], noted: list[dict[str, Any]]) -> dict[str, Any]:
    """一言を、その検討事項へのオープンのスレッドの最初の書き込みにして `items` の末尾に追加する。"""
    items = list(threads.get("items") or [])
    numbers = [int(match.group(1)) for thread in items if isinstance(thread, dict) and (match := _THREAD_ID_PATTERN.match(str(thread.get("id", "")))) is not None]
    next_number = max(numbers, default=0) + 1
    for offset, item in enumerate(noted):
        thread_id = f"TH-{next_number + offset}"
        choice = item["user_choice"]
        items.append(
            {
                "id": thread_id,
                "target": item["id"],
                "status": "open",
                "tags": [],
                "summary": None,
                "events": [],
                # 一言は利用者が送信した書き込みとして、AI がまだ取り込んでいない状態にする
                "posts": [
                    {
                        "id": f"{thread_id}-1",
                        "author": "user",
                        "body": choice["note"],
                        "created": choice["at"],
                        "read": False,
                        "taken": None,
                        "seen": True,
                    }
                ],
            }
        )
    return {**threads, "items": items}


def _with_split_choices(comments: Any) -> dict[str, Any] | None:
    """本文を持つ案の選択の直後に同じ向けた先への新規スレッドの書き込みを追加し、案の選択から本文を削除する。該当が無ければ None を返却する。"""
    # レビュー中の書き込みが無い・並びを持たない: 変えない
    if not isinstance(comments, dict) or not isinstance(comments.get("items"), list):
        return None
    seq = int(comments.get("seq") or 0)
    items: list[Any] = []
    changed = False
    for comment in comments["items"]:
        # 本文を持たない書き込みと、案の選択でない書き込みはそのまま残す
        if not isinstance(comment, dict) or comment.get("choice") is None or comment.get("body") is None:
            items.append(comment)
            continue
        changed = True
        seq += 1
        items.append({key: value for key, value in comment.items() if key != "body"})
        items.append({"id": f"C-{seq}", "target": comment["target"], "body": comment["body"], "created": comment["created"]})
    if not changed:
        return None
    return {**comments, "seq": seq, "items": items}


def _load(path: Path) -> Any:
    """YAML を読み込む。読み込めなければ RuntimeError を送出する。"""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise RuntimeError(f"{path.name} を YAML として読めません") from error


def _replace(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。途中で失敗したら残った一時ファイルを削除する。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
