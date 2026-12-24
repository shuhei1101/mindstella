"""MindStella のセッションに毎回守らせる決まりを、共通の決まりとワークスペースだけの決まりのファイルから読んで重ねる。"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

import yaml
from jsonschema import Draft202012Validator

from home_settings import home_settings_path
from kinds import records_root
from readme import PLUGIN_DIR
from store import SCHEMA_DIR, as_dict, as_dicts, as_str, as_str_or_none, schema_errors

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = logging.getLogger("mindstella.rules")

# 共通の決まり（MindStella の設定のフォルダの中）とワークスペースだけの決まり（記録のフォルダの中）のファイル名
RULES_FILE = "rules.yaml"

# 両方の決まりのファイルを確認するスキーマ（SCHEMA_DIR の中）
RULES_SCHEMA = "rules.schema.json"

# 共通の決まりのファイルが無いときにそのまま複製する、プラグインが持つ最初の決まり
INITIAL_RULES_FILE = PLUGIN_DIR / "content" / "initial-rules.yaml"


@dataclass(frozen=True, slots=True, kw_only=True)
class Rule:
    """決まり 1 件。"""

    content: str
    # 補足。無ければ None
    note: str | None

    def to_dict(self) -> dict[str, str | None]:
        """『再開の状況』の応答の `rules[]` の 1 件を返却する。"""
        return {"content": self.content, "note": self.note}


def common_rules_path(environ: Mapping[str, str]) -> Path:
    """`${XDG_CONFIG_HOME:-~/.config}/mindstella/rules.yaml` の絶対パスを返却する。"""
    return home_settings_path(environ).parent / RULES_FILE


def load_rules(root: Path | None, *, environ: Mapping[str, str] = os.environ) -> list[Rule]:
    """共通の決まりの後にワークスペースだけの決まりを重ねて返却する（root が None なら共通の決まりのみ）。読み込めないファイルは記録して 0 件にする。"""
    common = _read_rules(common_rules_path(environ))
    workspace = [] if root is None else _read_rules(records_root(root) / RULES_FILE)
    return [*common, *workspace]


def ensure_common_rules(environ: Mapping[str, str], *, initial: Path = INITIAL_RULES_FILE) -> bool:
    """共通の決まりのファイルが無ければ最初の決まりを複製して作り、作ったかを返却する。例外を送出しない。"""
    path = common_rules_path(environ)
    # ファイルがある: 中身が空・読み込めなくても、利用者の決まりとして書き換えない
    if path.exists():
        return False
    temp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 同じフォルダの一時ファイルに書き込んでから置き換え、書きかけのファイルを残さない
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=f".{RULES_FILE}.", delete=False) as temp:
            temp_name = temp.name
            temp.write(initial.read_bytes())
        os.replace(temp_name, path)
    except OSError as error:
        # 作れない: 一時ファイルを削除して記録し、起動は止めない
        if temp_name is not None:
            Path(temp_name).unlink(missing_ok=True)
        logger.exception("毎回守らせる決まりのファイルを作れません: %s: %s", path, error)
        return False
    logger.info("毎回守らせる決まりのファイルを作りました: %s", path)
    return True


def _read_rules(path: Path) -> list[Rule]:
    """1 つの決まりのファイルを読み込む。無い・空なら記録せずに空、読み込めない・スキーマに合わないなら記録して空。"""
    # ファイルが無い: 決まりを書いていないので 0 件
    if not path.exists():
        return []
    try:
        data = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        logger.warning("毎回守らせる決まりを読み込めず 0 件にしました: %s: %s", path, error)
        return []
    # 空のファイル（YAML が null）: 決まり 0 件として記録しない
    if data is None:
        return []
    problems = sorted(schema_errors(_validator(), data), key=lambda problem: list(problem.absolute_path))
    # スキーマに合わない: 最初の違反の場所と理由を記録して 0 件
    if problems:
        location = "/".join(str(part) for part in problems[0].absolute_path) or "(ルート)"
        logger.warning(
            "毎回守らせる決まりがスキーマに合わず 0 件にしました: %s: %s: %s", path, location, problems[0].message
        )
        return []
    return [
        Rule(content=as_str(row["content"]), note=as_str_or_none(row.get("note")))
        for row in as_dicts(as_dict(data)["rules"])
    ]


def _validator() -> Draft202012Validator:
    """決まりのファイルのスキーマの検査器を返却する。"""
    schema = cast("dict[str, object]", json.loads((SCHEMA_DIR / RULES_SCHEMA).read_text(encoding="utf-8")))
    return Draft202012Validator(schema)
