"""資料の Markdown を mdmark の今の記載方法（JSON のマーカー・map の図）へ移す（v0.13.0 の移し替え）。"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import TypeGuard

import yaml
from kinds import RECORD_DIR, SETTINGS_FILE
from store import dump_yaml, remove_files, write_temp

# `npx` に引き渡す mdmark の取得元の書式（`{ref}` にタグ）
MDMARK_REPO_SPEC = "github:shuhei1101/mdmark#{ref}"

# 一時の mdmark の設定の `version`。ここから `v0.11.0`（マーカーの JSON）と `v0.13.0`（map）の手順が該当する
MDMARK_BASE_VERSION = "v0.10.0"

# 設定されていれば `npx -y {取得元}` の代わりに呼ぶコマンド（空白区切り）
MDMARK_COMMAND_ENV = "MINDSTELLA_MDMARK_COMMAND"

# 一時の mdmark の設定のファイル名と、mdmark がコピーを配置するフォルダ名（どちらも `.mindstella/` の下）
_TEMP_CONFIG = "mdmark.config.yaml"
_MDMARK_WORK_DIR = ".mdmark"

# 設定の mdmark のバージョンの既定
_LATEST = "latest"

# 設定の mdmark のバージョンが無いか `latest` のときに呼ぶ mdmark のタグ。この移し替えが前提にした `v0.11.0`（マーカーの JSON）と `v0.13.0`（map）の手順までを適用する
MDMARK_MIGRATION_REF = "v0.13.0"

# 一時の設定が対象にする資料の Markdown と、mdmark の点検が求める書き出し先（どちらも `.mindstella/` からの相対。書き出し先は終わりに削除する `.mdmark/` の下）
_DOCS_GLOB = "docs/**/*.md"
_BUILD_OUT = f"{_MDMARK_WORK_DIR}/site.html"

# 標準出力のうち、移行の報告の行の頭
_REPORT_PREFIX = "  docs/"


def migrate(root: Path) -> tuple[list[str], list[str]]:
    """mdmark の `upgrade` で資料を移し、追記された map の種類を config.yaml へ移す。変えたファイルと報告の行を返却する。"""
    record = root / RECORD_DIR
    config_path = record / SETTINGS_FILE
    loaded: object = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    settings: dict[str, object] = loaded if _is_dict(loaded) else {}
    before = _snapshot(record)
    temp_config = record / _TEMP_CONFIG
    temp_config.write_text(
        dump_yaml({"version": MDMARK_BASE_VERSION, "build": {"include": [_DOCS_GLOB], "out": _BUILD_OUT}}),
        encoding="utf-8",
    )
    try:
        result = _run_upgrade(record, temp_config, _mdmark_ref(settings))
        if result.returncode != 0:
            raise RuntimeError(f"mdmark の変換が失敗しました: {result.stdout}{result.stderr}")
        upgraded: object = yaml.safe_load(temp_config.read_text(encoding="utf-8"))
        mdmark_map = upgraded.get("map") if _is_dict(upgraded) else None
    finally:
        _remove_temp(record)
    changed = [f"{RECORD_DIR}/{name}" for name, body in _snapshot(record).items() if before.get(name) != body]
    if mdmark_map:
        _write_map(config_path, settings, mdmark_map)
        changed.append(f"{RECORD_DIR}/{SETTINGS_FILE}")
    report = [line for line in result.stdout.splitlines() if line.startswith(_REPORT_PREFIX)]
    return changed, report


def _mdmark_ref(settings: dict[str, object]) -> str:
    """設定の `mdmark.version` から、取得元の ref を決める。"""
    mdmark = settings.get("mdmark")
    version = mdmark.get("version") if _is_dict(mdmark) else None
    # 設定にタグが無いか `latest`: この移し替えの手順を作った時点のタグを呼ぶ。タグがあればそのタグを呼ぶ
    return MDMARK_MIGRATION_REF if version in (None, _LATEST) else str(version)


def _run_upgrade(record: Path, temp_config: Path, ref: str) -> subprocess.CompletedProcess[str]:
    """mdmark の CLI の `upgrade --yes` を、記録のフォルダを作業場所にして呼ぶ。"""
    override = os.environ.get(MDMARK_COMMAND_ENV)
    command = shlex.split(override) if override else ["npx", "-y", MDMARK_REPO_SPEC.format(ref=ref)]
    try:
        return subprocess.run(
            [*command, "upgrade", "--yes", "--config", str(temp_config)],
            cwd=record,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        raise RuntimeError(f"mdmark の変換が失敗しました: {error}") from error


def _snapshot(record: Path) -> dict[str, bytes]:
    """資料の Markdown の中身を、記録のフォルダからの相対パスごとに読み込む。"""
    return {
        path.relative_to(record).as_posix(): path.read_bytes()
        for path in sorted((record / "docs").rglob("*.md"))
        if path.is_file()
    }


def _remove_temp(record: Path) -> None:
    """一時の mdmark の設定と mdmark のコピーを削除する。"""
    (record / _TEMP_CONFIG).unlink(missing_ok=True)
    shutil.rmtree(record / _MDMARK_WORK_DIR, ignore_errors=True)


def _write_map(config_path: Path, settings: dict[str, object], mdmark_map: object) -> None:
    """config.yaml の `mdmark.map` に map を入れ（`version` はそのまま）、キーの並びを保って書き換える。"""
    current = settings.get("mdmark")
    settings["mdmark"] = {**(current if _is_dict(current) else {}), "map": mdmark_map}
    temp = write_temp(config_path, dump_yaml(settings))
    try:
        os.replace(temp, config_path)
    except OSError:
        remove_files([temp])
        raise


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)
