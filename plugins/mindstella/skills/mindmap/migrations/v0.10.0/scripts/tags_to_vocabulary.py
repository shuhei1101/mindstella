"""項目とスレッドが使用しているタグを、説明なしで設定の語彙（`tags`）へ登録する（v0.10.0 の移し替え）。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TypeGuard

import yaml
from kinds import KINDS
from store import RECORD_DIR, dump_yaml, remove_files, write_temp

# 設定のファイルの、ワークスペースからの相対パス
CONFIG_PATH = f"{RECORD_DIR}/config.yaml"

# スレッドのファイルの、ワークスペースからの相対パス
_THREADS_PATH = f"{RECORD_DIR}/threads.yaml"

# 語彙を配置するキーと、無いときにその後ろへ配置するキー
_VOCABULARY_KEY = "tags"
_VOCABULARY_AFTER_KEY = "categories"


def migrate(root: Path) -> list[str]:
    """使用しているタグを語彙へ追加して書き込み、変えたファイルの名前を返却する（追加するものも並びの変わりも無ければ空）。"""
    config_path = root / CONFIG_PATH
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    # 一番上が辞書でない
    if not _is_dict(config):
        raise ValueError(f"{CONFIG_PATH} の形が崩れています")
    current = _vocabulary_entries(config.get(_VOCABULARY_KEY))
    known = {entry["name"] for entry in current}
    # 今の語彙に無い名前だけを追加し、全体を名前の順に並べる（今の要素の説明は残す）
    added: list[dict[str, object]] = [{"name": name} for name in sorted(_used_tags(root) - known)]
    entries = sorted([*current, *added], key=lambda entry: str(entry["name"]))
    # 追加する名前が無く、並びも変わらない: 何も書き込まない
    if not added and entries == current:
        return []
    updated = _with_vocabulary(config, entries)
    temp = write_temp(config_path, dump_yaml(updated))
    try:
        os.replace(temp, config_path)
    except OSError:
        # 置き換えられなかった一時ファイルは残さず、元の失敗を再送信する
        remove_files([temp])
        raise
    return [CONFIG_PATH]


def _vocabulary_entries(tags: object) -> list[dict[str, object]]:
    """設定の `tags` のうち、名前が空でない文字列の要素だけを返却する。"""
    if not _is_list(tags):
        return []
    return [
        entry
        for entry in tags
        if _is_dict(entry) and isinstance(entry.get("name"), str) and entry["name"]
    ]


def _used_tags(root: Path) -> set[str]:
    """種類ごとの YAML の項目とスレッドが持つ `tags` の、空でない文字列を集める（読み込めないファイルと構造の合わない要素は飛ばす）。"""
    names: set[str] = set()
    files = [f"{RECORD_DIR}/{spec.file}" for spec in KINDS.values()] + [_THREADS_PATH]
    for relative in files:
        path = root / relative
        # 無いファイルは飛ばす
        if not path.is_file():
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not _is_dict(data):
            continue
        items = data.get("items")
        if not _is_list(items):
            continue
        for item in items:
            tags = item.get("tags") if _is_dict(item) else None
            if _is_list(tags):
                names.update(tag for tag in tags if isinstance(tag, str) and tag)
    return names


def _with_vocabulary(config: dict[str, object], entries: list[dict[str, object]]) -> dict[str, object]:
    """設定のキーの並びを保って `tags` を置き換える（無ければ `categories` の後ろ、それも無ければ末尾に配置する）。"""
    # 語彙のキーが既にある: その位置で置き換える
    if _VOCABULARY_KEY in config:
        return {
            key: (entries if key == _VOCABULARY_KEY else value) for key, value in config.items()
        }
    updated: dict[str, object] = {}
    for key, value in config.items():
        updated[key] = value
        # categories の後ろに配置する
        if key == _VOCABULARY_AFTER_KEY:
            updated[_VOCABULARY_KEY] = entries
    # categories が無かった: 末尾に配置する
    updated.setdefault(_VOCABULARY_KEY, entries)
    return updated


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。読み込んだ値の要素を `object` のまま絞り込む。"""
    return isinstance(value, list)
