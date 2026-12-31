"""本文と埋め込むファイルのフォルダをワークスペースの直下へ移し、本文の参照と配信の設定を書き換えて、release/ を削除する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import TypeGuard

import yaml

# 記録のフォルダ（ワークスペースの直下からの相対パス）
RECORD_DIR = ".mindstella"

# 記録のフォルダから直下へ同じ名前で移すフォルダ（本文と埋め込むファイル）
MOVED_DIRS = ("docs", "files")

# 削除する記録のフォルダの中のフォルダ（書き出した資料のコピー）
RELEASE_DIR = "release"

# body を書き換える種類ごとの YAML（記録のフォルダからの相対パス）
KIND_FILES = (
    "decisions.yaml",
    "tasks.yaml",
    "research.yaml",
    "docs.yaml",
    "terms.yaml",
    "notes.yaml",
    "logs.yaml",
)

# before.body を書き換える変更履歴の YAML（記録のフォルダからの相対パス）
HISTORY_FILE = "history.yaml"

# paths_base・paths を書き換える配信の設定（記録のフォルダからの相対パス）
SOURCE_CONFIG_FILE = "dev-docs.yaml"

# v0.14.0 の 7 手順目 rename_source_config が改名した後の配信の設定。2 度当てたときに SOURCE_CONFIG_FILE が無ければこちらを参照する
RENAMED_SOURCE_CONFIG_FILE = "project-index.yaml"

# 書き換える body・before.body の値の頭
OLD_BODY_PREFIX = "docs/"

# 書き換えた後の値の頭（記録のフォルダから直下の docs/ を指す）
NEW_BODY_PREFIX = "../docs/"

# 配信の設定に追加する paths_base の値。このキーを持つ設定は移し替え済みとして扱う
PATHS_BASE = ".."


def migrate(root: Path) -> list[str]:
    """本文と埋め込むファイルを直下へ移し、本文の参照と配信の設定を書き換え、release/ を削除して、変えたファイルとフォルダを返却する。"""
    records = root / RECORD_DIR
    config_path = records / SOURCE_CONFIG_FILE
    # 配信の設定を改名した後に当て直した: 改名した後の設定で移し替え済みかを見分け、書き換えもそちらにする
    if not config_path.exists():
        config_path = records / RENAMED_SOURCE_CONFIG_FILE
    config = _load(config_path)
    migrated = _is_dict(config) and "paths_base" in config
    # まだ移し替えていないのに直下に同じ名前のフォルダがある: 利用者のファイルと混ぜず、何も書き込まずに止める
    if not migrated:
        existing = [name for name in MOVED_DIRS if (root / name).exists()]
        if existing:
            names = "、".join(f"{name}/" for name in existing)
            raise RuntimeError(
                f"ワークスペースの直下に {names} が既にあります。改名してからワークスペースを開き直してください"
            )
    writes: dict[Path, str] = {}
    # 種類ごとの YAML の項目の body を書き換える
    for file_name in KIND_FILES:
        path = records / file_name
        data = _load(path)
        if not _is_dict(data):
            continue
        items = data.get("items")
        if not _is_list(items):
            continue
        new_items = [_moved_item(item) for item in items]
        if new_items != items:
            writes[path] = _dump({**data, "items": new_items})
    # 変更履歴の各回の before.body を書き換える
    history_path = records / HISTORY_FILE
    history = _load(history_path)
    rows = history.get("items") if _is_dict(history) else None
    if _is_dict(history) and _is_dict(rows):
        new_rows = {item_id: _moved_row(row) for item_id, row in rows.items()}
        if new_rows != rows:
            writes[history_path] = _dump({**history, "items": new_rows})
    # 移し替えていない配信の設定: paths_base を追加し、種類の行の paths を直下からのパスにする
    if _is_dict(config) and not migrated:
        writes[config_path] = _dump(_moved_config(config))
    _replace_all(writes)
    changed = [path.relative_to(root).as_posix() for path in writes]
    # 記録のフォルダにある本文と埋め込むファイルのフォルダを直下へ移す
    for name in MOVED_DIRS:
        source = records / name
        if source.is_dir():
            os.replace(source, root / name)
            changed.append(f"{name}/")
    # 書き出した資料のコピーを削除する
    release = records / RELEASE_DIR
    if release.is_dir():
        shutil.rmtree(release)
        changed.append(f"{RECORD_DIR}/{RELEASE_DIR}/")
    return changed


def _moved_config(config: dict[str, object]) -> dict[str, object]:
    """paths_base を追加し、種類の行の paths を記録のフォルダの中の YAML を直下から指すパスにした設定を返却する。"""
    kind_files = {file_name.removesuffix(".yaml"): file_name for file_name in KIND_FILES}
    documents = config.get("documents")
    new_documents = documents
    if _is_list(documents):
        new_documents = [
            # 種類の行だけを書き換える（ほかの行は利用者が書き込んだものとして残す）
            {**row, "paths": [f"{RECORD_DIR}/{kind_files[str(row['id'])]}"]}
            if _is_dict(row) and row.get("id") in kind_files
            else row
            for row in documents
        ]
    return {**config, "documents": new_documents, "paths_base": PATHS_BASE}


def _moved_body(body: object) -> object:
    """`docs/` で始まる body を `../docs/` で始まる値にする（ほかの値はそのまま）。"""
    if isinstance(body, str) and body.startswith(OLD_BODY_PREFIX):
        return f"{NEW_BODY_PREFIX}{body.removeprefix(OLD_BODY_PREFIX)}"
    return body


def _moved_item(item: object) -> object:
    """項目の body を直下の本文を指すパスにした項目を返却する（書き換えが無ければ同じ項目）。"""
    if not _is_dict(item) or "body" not in item:
        return item
    body = _moved_body(item["body"])
    return item if body == item["body"] else {**item, "body": body}


def _moved_row(row: object) -> object:
    """変更履歴の行の各回の before.body を直下の本文を指すパスにした行を返却する（書き換えが無ければ同じ行）。"""
    if not _is_dict(row):
        return row
    entries = row.get("history")
    if not _is_list(entries):
        return row
    new_entries = [_moved_entry(entry) for entry in entries]
    return row if new_entries == entries else {**row, "history": new_entries}


def _moved_entry(entry: object) -> object:
    """変更履歴の 1 回の before.body を直下の本文を指すパスにした回を返却する（書き換えが無ければ同じ回）。"""
    if not _is_dict(entry):
        return entry
    before = entry.get("before")
    if not _is_dict(before) or "body" not in before:
        return entry
    body = _moved_body(before["body"])
    return entry if body == before["body"] else {**entry, "before": {**before, "body": body}}


def _load(path: Path) -> object:
    """YAML を読み込む。無ければ None。"""
    if not path.is_file():
        return None
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise RuntimeError(f"{path.name} を YAML として読めません") from error


def _dump(data: object) -> str:
    """記録の YAML の記載方法（日本語をそのまま・キーの並びを保つ）で文字列にする。"""
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def _replace_all(writes: dict[Path, str]) -> None:
    """全てのファイルを一時ファイルに書き込んでから置き換える。途中で失敗したら残った一時ファイルを削除する。"""
    temps: list[tuple[Path, Path]] = []
    try:
        for path, text in writes.items():
            handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text)
            temps.append((Path(temp), path))
        for temp, path in temps:
            os.replace(temp, path)
    finally:
        for temp, _ in temps:
            temp.unlink(missing_ok=True)


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。読み込んだ値の要素を `object` のまま絞り込む。"""
    return isinstance(value, list)
