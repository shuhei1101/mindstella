"""設定の更新（`update_settings`）の引数の確認・設定の置き換え・設定の書き込み。"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, cast

from mindstella.integrations.mdmark.mdmark_ref import MDMARK_LATEST, is_supported_tag
from mindstella.shared.errors import ArgumentError, SchemaMismatchError, SettingsInvalidError
from mindstella.shared.kinds import RECORD_DIR, SETTINGS_FILE, records_root
from mindstella.shared.store import (
    WHOLE_PATH,
    Workspace,
    as_settings,
    build_mismatch_error,
    check_settings,
    dump_yaml,
    format_path,
    is_dict,
    load_display_validator,
    load_workspace,
    remove_files,
    schema_errors,
    validate_workspace,
    write_failed,
    write_temp,
)

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.shared.record_types import Settings

# `update_settings` の `settings` に引き渡せるキー
EDITABLE_KEYS = (
    "summary",
    "description",
    "links",
    "history_limit",
    "display",
    "transcription",
    "mdmark",
    "compact_docs",
    "feedback_check",
)

# 値が `null` のときに削除してよい任意のキー
REMOVABLE_KEYS = ("description", "links", "history_limit", "display", "transcription", "compact_docs", "feedback_check")

# 引き渡すと引数の誤りにする、削除した設定のキー
REMOVED_KEYS = ("goal", "phases", "playbooks", "targets", "target_label", "categories")

# mdmark の設定のキーと、そのうち `update_settings` で書き換えられるキー
_MDMARK_KEY = "mdmark"
_MDMARK_EDITABLE_KEYS = ("version", "map", "media")

# 表示の既定の書き換えの本文に必須のキー（これ以外のキーは受け付けない）
_DISPLAY_KEYS = ("visible_kinds",)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingsStage:
    """書き込む前にメモリの上で適用した設定。"""

    # 適用した後の設定
    settings: Settings
    # 変わった設定のキー
    changed: list[str]


def validate_settings_input(settings: Mapping[str, object]) -> None:
    """`settings` のキーを、書き換える前に確認する。"""
    removed = [key for key in settings if key in REMOVED_KEYS]
    # 削除したキーを引き渡した
    if removed:
        msg = "settings"
        raise ArgumentError(msg, f"削除したキーです: {'・'.join(removed)}")
    lines = _settings_key_lines(settings)
    # 書き換えられないキー・削除できないキーの null・空の settings
    if lines:
        raise SchemaMismatchError(lines)


def merge_settings(current: Settings, settings: Mapping[str, object]) -> tuple[Settings, list[str]]:
    """今の設定に引き渡したキーを適用し、置き換えた設定と、値が変わった・消えたキーの名前を返却する。"""
    # キーの並びを保つため、今の設定のコピーに適用する
    merged = dict(current)
    changed: list[str] = []
    for key, value in settings.items():
        # null: キーを削除する（元から無ければ変わらない）
        if value is None:
            if key in merged:
                del merged[key]
                changed.append(key)
            continue
        # mdmark: 引き渡した version・map・media を適用し（map・media は丸ごと置き換える）、引き渡さなかったキーを残す
        current_value = merged.get(key)
        if key == _MDMARK_KEY and is_dict(current_value) and is_dict(value):
            value = {**current_value, **value}
        # 前と値が違う（無かったキーを含む）ものだけを変わったキーにする
        if key not in merged or merged[key] != value:
            changed.append(key)
        merged[key] = value
    return as_settings(merged), changed


def save_settings(workspace: Workspace, settings: Settings) -> list[str]:
    """設定を検証してから `config.yaml` を置き換える。変わらなければ書き込まずに空を返却する。"""
    # 設定が変わらない: 書き込まない
    if settings == workspace.settings:
        return []
    # 差し替えた後のワークスペース全体を検証する
    changed = replace(workspace, raw={**workspace.raw, SETTINGS_FILE: settings})
    problems = validate_workspace(changed)
    if problems:
        raise build_mismatch_error(problems, changed)
    # mdmark のバージョンを受け付けないタグへ変える: 書き込まない（変えない書き込みは残ったタグを拒まない）
    version = _mdmark_version(settings)
    if version != _mdmark_version(workspace.settings) and version is not None and version != MDMARK_LATEST and not is_supported_tag(version):
        raise SchemaMismatchError(
            [f"{SETTINGS_FILE}: mdmark.version: {version} は受け付けません。v0.16.0 より後のタグか latest を指定してください"]
        )
    path = records_root(workspace.root) / SETTINGS_FILE
    try:
        temp = write_temp(path, dump_yaml(settings))
    except OSError as error:
        raise write_failed(path, error) from error
    try:
        os.replace(temp, path)
    except OSError as error:
        # 置き換えられなかった一時ファイルは残さない
        remove_files([temp])
        raise write_failed(path, error) from error
    return [f"{RECORD_DIR}/{SETTINGS_FILE}"]


def _mdmark_version(settings: Mapping[str, object]) -> str | None:
    """設定の `mdmark.version` を返却する（無ければ None）。"""
    mdmark = settings.get("mdmark")
    if not isinstance(mdmark, Mapping):
        return None
    version = cast("Mapping[str, object]", mdmark).get("version")
    return version if isinstance(version, str) else None


def stage_settings(workspace: Workspace, settings: Mapping[str, object]) -> SettingsStage:
    """引数を確認し、設定を置き換え、書き込まずに結果を返却する。"""
    validate_settings_input(settings)
    merged, changed = merge_settings(workspace.settings, settings)
    return SettingsStage(settings=merged, changed=changed)


def update_settings(root: Path, settings: dict[str, object]) -> dict[str, object]:
    """引数を確認し、設定を置き換えて書き込む。"""
    workspace = load_workspace(root)
    staged = stage_settings(workspace, settings)
    files = save_settings(workspace, staged.settings)
    return {"changed": staged.changed, "files": files}


def update_display(root: Path, body: Mapping[str, object]) -> dict[str, object]:
    """要求の本文の `visible_kinds` で `config.yaml` の `display` だけを丸ごと置き換える。"""
    # 本文に必須のキーがあるか
    for key in _DISPLAY_KEYS:
        if key not in body:
            msg = f"{key}: 渡してください"
            raise SettingsInvalidError(msg)
    # 決めたキーのほか（削除した network_look を含む）は受け付けない
    unknown = [key for key in body if key not in _DISPLAY_KEYS]
    if unknown:
        raise SettingsInvalidError("、".join(f"{key}: 知らないキーです" for key in unknown))
    # 本文の値を、設定のスキーマの display と突き合わせる
    display = {key: body[key] for key in _DISPLAY_KEYS}
    found = sorted(
        schema_errors(load_display_validator(), display),
        key=lambda error: list(error.absolute_path),
    )
    if found:
        raise SettingsInvalidError(
            "、".join(f"{format_path(error.absolute_path)}: {error.message}" for error in found)
        )
    # 崩れた config.yaml の上には追記しない
    _, problems = check_settings(root)
    if problems:
        raise build_mismatch_error(problems)
    # 読み込んだ設定の display を置き換える（キーの並びは保ち、無ければ末尾に追加する）
    workspace = load_workspace(root)
    settings = as_settings({**workspace.settings, "display": display})
    # 変更履歴にも書き換えのまとまりにも入れず、設定だけを書き込む
    save_settings(workspace, settings)
    return {"display": display}


def _settings_key_lines(settings: Mapping[str, object]) -> list[str]:
    """`settings` が空か、書き換えられないキー・削除できないキーの null を持つときの、問題ごとの行を返却する。"""
    # 何も引き渡していない
    if not settings:
        return [f"{SETTINGS_FILE}: {WHOLE_PATH}: 1 つ以上のキーを渡してください"]
    lines: list[str] = []
    for key, value in settings.items():
        # 書き換えられないキー
        if key not in EDITABLE_KEYS:
            lines.append(f"{SETTINGS_FILE}: {key}: このツールでは書き換えられません")
        # 必須のキーを null で削除しようとした
        elif value is None and key not in REMOVABLE_KEYS:
            lines.append(f"{SETTINGS_FILE}: {key}: null で消せません")
        # mdmark は version・map・media だけを書き換えられる（map・media の中身は設定のスキーマとの突き合わせで弾く）
        elif key == _MDMARK_KEY and is_dict(value):
            lines.extend(
                f"{SETTINGS_FILE}: {_MDMARK_KEY}.{name}: 書き換えられないキー"
                for name in value
                if name not in _MDMARK_EDITABLE_KEYS
            )
    return lines
