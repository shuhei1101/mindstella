"""設定と項目から議論のキーを削除し、残す値をタグと本文へ移す（v0.14.0 の移し替え）。"""

from __future__ import annotations

import html as html_lib
import os
import tempfile
from pathlib import Path
from typing import TypeGuard

import yaml

# 記録のフォルダ（ワークスペースの直下からの相対パス）
RECORD_DIR = ".mindstella"

# 設定のファイル（記録のフォルダからの相対パス）
_CONFIG_FILE = "config.yaml"

# 本文を配置するフォルダ（記録のフォルダからの相対パス）
_BODY_DIR = "docs"

# `.mindstella/config.yaml` から削除するキー
REMOVED_SETTING_KEYS = ("goal", "phases", "playbooks", "targets", "target_label", "categories")

# 値を移さずに削除する項目のキー
DROPPED_ITEM_KEYS = ("phase", "weight", "deliverable")

# タグへ移す項目のキー
_TAG_KEYS = ("target", "category")

# 本文の表へ移す項目のキー
_BODY_KEYS = ("attrs", "angles", "confidence")

# 書き換える種類ごとの YAML（記録のフォルダからの相対パス）
KIND_FILES = (
    "decisions.yaml",
    "tasks.yaml",
    "research.yaml",
    "docs.yaml",
    "terms.yaml",
    "notes.yaml",
    "logs.yaml",
)


def migrate(root: Path) -> list[str]:
    """設定と項目から削除するキーを削除し、残す値をタグと本文へ移して、変えたファイルを返却する。"""
    records = root / RECORD_DIR
    writes: dict[Path, str] = {}
    config_path = records / _CONFIG_FILE
    config = _load(config_path)
    # 設定が削除するキーを持つ: 並びを保って削除する
    if _is_dict(config) and any(key in config for key in REMOVED_SETTING_KEYS):
        kept = {key: value for key, value in config.items() if key not in REMOVED_SETTING_KEYS}
        writes[config_path] = _dump(kept)
    for file_name in KIND_FILES:
        path = records / file_name
        data = _load(path)
        if not _is_dict(data):
            continue
        items = data.get("items")
        if not _is_list(items):
            continue
        changed = False
        new_items: list[object] = []
        for item in items:
            # 削除するキーを持たない項目はそのまま
            if not _is_dict(item) or not _has_removed_key(item):
                new_items.append(item)
                continue
            new_items.append(_convert_item(item, records, writes))
            changed = True
        if changed:
            writes[path] = _dump({**data, "items": new_items})
    _replace_all(writes)
    return [path.relative_to(root).as_posix() for path in writes]


def _has_removed_key(item: dict[str, object]) -> bool:
    """項目が削除するキーを 1 つでも持つか。"""
    return any(key in item for key in (*_TAG_KEYS, *_BODY_KEYS, *DROPPED_ITEM_KEYS))


def _convert_item(item: dict[str, object], records: Path, writes: dict[Path, str]) -> dict[str, object]:
    """1 項目の対象・カテゴリーをタグへ、属性・観点・確かさを本文の表へ移し、削除するキーを除いた項目を返却する。"""
    converted = dict(item)
    listed = converted.get("tags") or []
    tags = list(listed) if _is_list(listed) else []
    names = {tag.get("name") for tag in tags if _is_dict(tag)}
    for key in _TAG_KEYS:
        value = converted.get(key)
        name = f"topic:{value}"
        # 値があり、同じ名前のタグが無い: 末尾に追加する
        if isinstance(value, str) and value and name not in names:
            tags.append({"name": name})
            names.add(name)
    if tags:
        converted["tags"] = tags
    sections = _body_sections(converted)
    if sections:
        body_name = converted.get("body")
        # 本文が無い: docs/{ID}.md を作って指す
        if not isinstance(body_name, str):
            body_name = f"{_BODY_DIR}/{converted['id']}.md"
            converted["body"] = body_name
        body_path = records / body_name
        current = writes.get(body_path)
        if current is None:
            current = body_path.read_text(encoding="utf-8") if body_path.is_file() else ""
        writes[body_path] = _append_sections(current, sections, html=body_name.endswith(".html"))
    for key in (*_TAG_KEYS, *_BODY_KEYS, *DROPPED_ITEM_KEYS):
        converted.pop(key, None)
    return converted


def _body_sections(item: dict[str, object]) -> list[tuple[str, list[tuple[str, str]]]]:
    """本文の末尾に追加する見出しと表の行（属性・観点と確かさ）を返却する。"""
    sections: list[tuple[str, list[tuple[str, str]]]] = []
    attrs = item.get("attrs")
    if _is_dict(attrs) and attrs:
        sections.append(("属性", [(str(key), str(value)) for key, value in attrs.items()]))
    rows: list[tuple[str, str]] = []
    angles = item.get("angles")
    if _is_list(angles) and angles:
        rows.append(("観点", "・".join(str(angle) for angle in angles)))
    confidence = item.get("confidence")
    if confidence is not None:
        rows.append(("確かさ", str(confidence)))
    if rows:
        sections.append(("観点と確かさ", rows))
    return sections


def _append_sections(
    text: str, sections: list[tuple[str, list[tuple[str, str]]]], *, html: bool
) -> str:
    """本文の末尾に、見出しと表を追加した本文を返却する。"""
    blocks: list[str] = []
    for heading, rows in sections:
        # HTML の本文: 見出しと table で追加する
        if html:
            cells = "".join(
                f"<tr><td>{html_lib.escape(key)}</td><td>{html_lib.escape(value)}</td></tr>"
                for key, value in rows
            )
            blocks.append(f"<h2>{heading}</h2>\n<table><tbody>{cells}</tbody></table>")
        else:
            lines = [f"## {heading}", "", "| キー | 値 |", "| --- | --- |"]
            lines += [f"| {_markdown_cell(key)} | {_markdown_cell(value)} |" for key, value in rows]
            blocks.append("\n".join(lines))
    head = text.rstrip("\n")
    return (head + "\n\n" if head else "") + "\n\n".join(blocks) + "\n"


def _markdown_cell(text: str) -> str:
    """表のセルに入れる文字の `|` を打ち消し、改行を `<br>` にする。"""
    return text.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")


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
            path.parent.mkdir(parents=True, exist_ok=True)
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
