"""案の選択の一言を、送信済みはその検討事項へのスレッドの書き込みに、レビュー中はその検討事項への新規スレッドの書き込みに移して削除する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import TypeGuard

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
    writes: dict[str, object] = {}
    noted = _noted_decisions(loaded[_DECISIONS_FILE])
    # 一言を持つ利用者の選択がある: スレッドを追加し、利用者の選択から一言を削除する
    decisions = loaded[_DECISIONS_FILE]
    if noted and _is_dict(decisions):
        loaded_threads = loaded[_THREADS_FILE]
        threads: dict[str, object] = loaded_threads if _is_dict(loaded_threads) else {"items": []}
        writes[_DECISIONS_FILE] = _without_notes(decisions)
        writes[_THREADS_FILE] = _with_note_threads(threads, noted)
    comments = _with_split_choices(loaded[_COMMENTS_FILE])
    # 本文を持つレビュー中の案の選択がある: 新規スレッドの書き込みに分ける
    if comments is not None:
        writes[_COMMENTS_FILE] = comments
    for name, data in writes.items():
        _replace(paths[name], yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    return [f"{RECORD_DIR}/{name}" for name in (_DECISIONS_FILE, _THREADS_FILE, _COMMENTS_FILE) if name in writes]


# 一言を持つ検討事項と、その利用者の選択
type _Noted = tuple[dict[str, object], dict[str, object]]


def _noted_decisions(decisions: object) -> list[_Noted]:
    """`user_choice.note` を持つ検討事項と、その利用者の選択を並びの順に返却する。"""
    # 検討事項が無い・並びを持たない: 該当なし
    if not _is_dict(decisions):
        return []
    items = decisions.get("items")
    if not _is_list(items):
        return []
    noted: list[_Noted] = []
    for item in items:
        choice = item.get("user_choice") if _is_dict(item) else None
        if _is_dict(item) and _is_dict(choice) and choice.get("note") is not None:
            noted.append((item, choice))
    return noted


def _without_notes(decisions: dict[str, object]) -> dict[str, object]:
    """利用者の選択から `note` を削除した検討事項の並びを返却する（`updated` と変更履歴は変えない）。"""
    items: list[object] = []
    current = decisions["items"]
    for item in current if _is_list(current) else []:
        choice = item.get("user_choice") if _is_dict(item) else None
        # 一言を持つ利用者の選択だけを書き換える
        if _is_dict(item) and _is_dict(choice) and "note" in choice:
            item = {**item, "user_choice": {key: value for key, value in choice.items() if key != "note"}}
        items.append(item)
    return {**decisions, "items": items}


def _with_note_threads(threads: dict[str, object], noted: list[_Noted]) -> dict[str, object]:
    """一言を、その検討事項へのオープンのスレッドの最初の書き込みにして `items` の末尾に追加する。"""
    current = threads.get("items") or []
    items: list[object] = list(current) if _is_list(current) else []
    numbers = [int(match.group(1)) for thread in items if _is_dict(thread) and (match := _THREAD_ID_PATTERN.match(str(thread.get("id", "")))) is not None]
    next_number = max(numbers, default=0) + 1
    for offset, entry in enumerate(noted):
        thread_id = f"TH-{next_number + offset}"
        item, choice = entry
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


def _with_split_choices(comments: object) -> dict[str, object] | None:
    """本文を持つ案の選択の直後に同じ向けた先への新規スレッドの書き込みを追加し、案の選択から本文を削除する。該当が無ければ None を返却する。"""
    # レビュー中の書き込みが無い・並びを持たない: 変えない
    current = comments.get("items") if _is_dict(comments) else None
    if not _is_dict(comments) or not _is_list(current):
        return None
    seq = int(str(comments.get("seq") or 0))
    items: list[object] = []
    changed = False
    for comment in current:
        # 本文を持たない書き込みと、案の選択でない書き込みはそのまま残す
        if not _is_dict(comment) or comment.get("choice") is None or comment.get("body") is None:
            items.append(comment)
            continue
        changed = True
        seq += 1
        items.append({key: value for key, value in comment.items() if key != "body"})
        items.append({"id": f"C-{seq}", "target": comment["target"], "body": comment["body"], "created": comment["created"]})
    if not changed:
        return None
    return {**comments, "seq": seq, "items": items}


def _load(path: Path) -> object:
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


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。読み込んだ値の要素を `object` のまま絞り込む。"""
    return isinstance(value, list)
