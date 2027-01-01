"""利用者が記載する 2 つのプロンプト（セッションプロンプト・ターンプロンプト）を、共通のファイルとワークスペースのファイルから読み込む。"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast

import jinja2
import yaml

from mindstella.shared.home_settings import home_settings_path
from mindstella.shared.kinds import records_root
from mindstella.shared.store import (
    as_dict,
    as_dicts,
    as_str,
    as_str_or_none,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

logger = logging.getLogger("mindstella.prompt_files")

# 読み込むプロンプトのファイル名（共通のファイルは MindStella の設定のフォルダ、ワークスペースのファイルは記録のフォルダの中）
PromptFileName = Literal["session-prompts.md", "turn-prompts.md"]

# 起動・再開・圧縮の際に注入するプロンプト
SESSION_PROMPTS_FILE: PromptFileName = "session-prompts.md"
# コメント・案の選択が届くたびに入力するプロンプト
TURN_PROMPTS_FILE: PromptFileName = "turn-prompts.md"

# 使用しなくなった決まりのファイル名（残っているかの確認のみに使用する）
OLD_RULES_FILE = "rules.yaml"


@dataclass(frozen=True, slots=True, kw_only=True)
class TextFile:
    """プロンプトか、圧縮の後に注入する文書 1 件の、パスと、読み込んだ本文か読み込めない理由。"""

    # 応答と注入文に出すパス
    path: str
    # UTF-8 で読み込んだ本文。読み込めないとき None
    body: str | None
    # 読み込めない理由（{例外の種類}: {メッセージ}）。読み込めたとき None
    reason: str | None


def common_file_path(environ: Mapping[str, str], name: str) -> Path:
    """`${XDG_CONFIG_HOME:-~/.config}/mindstella/{name}` の絶対パスを返却する。"""
    return home_settings_path(environ).parent / name


def load_prompts(
    name: PromptFileName, root: Path | None, *, environ: Mapping[str, str] = os.environ
) -> list[TextFile]:
    """共通のファイルの後にワークスペースのファイルを並べて返却する（root が None なら共通のみ）。無い・空のファイルは除き、読み込めないファイルは記録して理由を持たせる。"""
    files = [common_file_path(environ, name)]
    if root is not None:
        files.append(records_root(root) / name)
    prompts: list[TextFile] = []
    for file in files:
        # 利用者が作っていない: 記録せずに除く
        if not os.path.lexists(file):
            continue
        prompt = read_text_file(file, path=str(file))
        # 読み込めない: 記録し、理由を持たせて残す
        if prompt.body is None:
            logger.warning(
                "mindstella.prompt_files.unreadable path=%s reason=%s",
                file,
                prompt.reason,
                extra={"path": str(file), "reason": prompt.reason},
            )
            prompts.append(prompt)
            continue
        body = prompt.body.strip()
        # 空白のみのファイル: 記録せずに除く
        if body:
            prompts.append(replace(prompt, body=body))
    return prompts


def join_prompts(prompts: Sequence[TextFile]) -> str:
    """読み込めた本文を並びの順に、空行を 1 行挟んでつなぐ。改行は LF にそろえる。"""
    return "\n\n".join(
        prompt.body.replace("\r\n", "\n").replace("\r", "\n") for prompt in prompts if prompt.body is not None
    )


def read_text_file(file: Path, *, path: str) -> TextFile:
    """1 つのファイルを UTF-8 で読み込み、読み込めなければ理由を持たせて返却する。例外を送出しない。"""
    try:
        return TextFile(path=path, body=file.read_bytes().decode("utf-8"), reason=None)
    except (OSError, UnicodeDecodeError) as error:
        return TextFile(path=path, body=None, reason=f"{type(error).__name__}: {error}")


def has_old_rules(path: Path) -> bool:
    """前のバージョンの決まりのファイルに、決まりが残っているかを返却する。書き換えない。例外を送出しない。"""
    if not path.exists():
        return False
    try:
        data = cast("object", yaml.safe_load(path.read_bytes().decode("utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        # 読み込めない: 利用者の記載が残っているものとして知らせる
        return True
    # 空のファイルと、決まり 0 件のファイルは残っていない
    return data is not None and data != {"rules": []}


def render_context(status: dict[str, object], *, prompt_file: Path) -> str:
    """プロンプトファイルの `lang` の本文のうち `when` が真の部品を、並び順に描いて空行でつなぐ。"""
    prompt = as_dict(cast("object", yaml.safe_load(prompt_file.read_text(encoding="utf-8"))))
    env = jinja2.Environment(
        undefined=jinja2.StrictUndefined, autoescape=False, keep_trailing_newline=True
    )
    lang = prompt["lang"]
    rendered: list[str] = []
    for part in as_dicts(prompt["parts"]):
        when = as_str_or_none(part.get("when"))
        # 条件を持ち、偽: この部品を使用しない
        if when is not None and not env.compile_expression(_expression_of(when))(**status):
            continue
        text = next(as_str(entry["text"]) for entry in as_dicts(part["texts"]) if entry["lang"] == lang)
        rendered.append(env.from_string(text).render(**status).strip())
    return "\n\n".join(rendered)


def _expression_of(when: str) -> str:
    """`when` の `{{ 式 }}` から式を取り出す（括弧の無い式はそのまま）。"""
    stripped = when.strip()
    if stripped.startswith("{{") and stripped.endswith("}}"):
        return stripped[2:-2].strip()
    return stripped
