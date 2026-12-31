"""再開の状況を取得できない場合の注入文を、セッションプロンプトと圧縮の後に注入する文書だけから作り、標準出力へ出力する。

session_hook.py が、スキル専用の仮想環境の Python で子プロセスとして起動する。常駐サーバーと project-index は呼ばず、記録も読み込まない。
フックが標準出力をそのまま注入するため、標準出力には注入文のみを、失敗の理由は標準エラーに出力する。
使用方法（source は SessionStart の契機）:
{仮想環境の Python} entrypoints/resume_fallback.py {startup | resume | clear | compact}
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING, TextIO, cast

from mindstella.features.sessions.resume import load_compact_docs, unavailable_context
from mindstella.integrations.project_index.project_index import (
    ProjectIndexError,
    find_source_row,
    read_source_rows,
    settings_file,
    workspace_folder,
)
from mindstella.shared.errors import WorkspaceNotFoundError
from mindstella.shared.prompt_files import SESSION_PROMPTS_FILE, load_prompts
from mindstella.shared.store import check_settings, is_list

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


class _CliArgs(argparse.Namespace):
    """argparse で解析したコマンドの引数。"""

    source: str


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] = os.environ,
    stdout: TextIO | None = None,
) -> int:
    """セッションプロンプトと文書を読み込み、注入文を標準出力へ出力する。ワークスペースを特定できなければ共通のセッションプロンプトだけで続ける。"""
    parser = argparse.ArgumentParser(description="再開の状況を持たない注入文を出力する")
    parser.add_argument("source")
    args = parser.parse_args(argv, namespace=_CliArgs())
    root = find_root(environ)
    session_prompts = load_prompts(SESSION_PROMPTS_FILE, root, environ=environ)
    # 圧縮の後だけ、設定の文書を読み込む
    docs = load_compact_docs(root, compact_paths(root)) if root is not None and args.source == "compact" else []
    context = unavailable_context(
        args.source, session_prompts=session_prompts, compact_docs=docs, flow=_flow_of(environ)
    )
    print(context, file=sys.stdout if stdout is None else stdout)
    return 0


def find_root(environ: Mapping[str, str]) -> Path | None:
    """端末の設定のファイルから、環境変数の ID のワークスペースのフォルダを返却する。特定できなければ理由を出力して None。"""
    workspace_id = environ.get("MINDSTELLA_WORKSPACE")
    # ID が無い: どの行か決まらない
    if not workspace_id:
        _report("MINDSTELLA_WORKSPACE がありません")
        return None
    try:
        rows = read_source_rows(settings_file(environ))
    except (ProjectIndexError, UnicodeDecodeError) as error:
        _report(f"ワークスペースを特定できません: {error}")
        return None
    row = find_source_row({"sources": rows}, workspace_id)
    # 登録が無い
    if row is None:
        _report(f"端末の設定のファイルにワークスペースの行がありません: {workspace_id}")
        return None
    return workspace_folder(row)


def compact_paths(root: Path) -> list[str]:
    """設定の compact_docs のうち文字列のパスを、並びの順に返却する。設定を読み込めなければ理由を出力して空の並び。"""
    try:
        settings, problems = check_settings(root)
    except (WorkspaceNotFoundError, OSError, UnicodeDecodeError) as error:
        _report(f"設定を読み込めません: {error}")
        return []
    for problem in problems:
        _report(f"設定に誤りがあります: {problem.key}: {problem.detail}")
    # スキーマに合わない値も返却されるため、並びと文字列かを確認する
    paths = cast("object", settings.get("compact_docs"))
    if not is_list(paths):
        return []
    return [path for path in paths if isinstance(path, str)]


def _flow_of(environ: Mapping[str, str]) -> dict[str, str] | None:
    """`MINDSTELLA_FLOW`（`{配信元の ID}#{文書の ID}`）を進め方の文書の場所にする。無ければ None。"""
    source, separator, doc = (environ.get("MINDSTELLA_FLOW") or "").partition("#")
    return {"source": source, "doc": doc} if separator else None


def _report(reason: str) -> None:
    """続けられる失敗の理由を、標準エラーに 1 行で出力する。"""
    print(f"[mindstella] {' '.join(reason.split())}", file=sys.stderr)
