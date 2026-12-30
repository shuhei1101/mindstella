"""ワークスペースの直下の `README.md`（起動・接続のコマンド、スキルの呼び方、プレビューの URL）の組み立てと書き込み。"""

from __future__ import annotations

import os
import shlex
import uuid
from pathlib import Path

from errors import WriteFailedError
from workspace_id import workspace_id_of

# ワークスペースの直下に書き込むファイルの名前
README_FILE = "README.md"

# サーバーが書き込んだ README の 1 行目。この行で始まる README だけを書き直す
README_MARK = "<!-- mindstella:readme -->"

# `readme.py` を基準にしたプラグインのフォルダまでの階層（scripts → mindmap → skills → プラグイン）
_PLUGIN_DIR_DEPTH = 3

# 動いているサーバーのプラグインのフォルダ（起動のコマンドに使用する）
PLUGIN_DIR = Path(__file__).resolve().parents[_PLUGIN_DIR_DEPTH]

# プラグインのフォルダからの起動スクリプトのパス
LAUNCH_SCRIPT = "bin/mindstella"

# 起動のコマンドの後ろに並べる、付けられる引数と説明
LAUNCH_OPTIONS = (
    ("--flow {配信元の ID}#{文書の ID}", "進め方の文書"),
    ("--mcp-config {ファイル}", "追加の MCP の定義"),
    ("--plugin-dir {フォルダ}", "追加のプラグイン（何度でも）"),
)

# プレビューのセクションに、URL の代わりに書き込む行
PREVIEW_HINT = "MindStella のセッションにプレビューを頼むと URL が表示されます。"

# ドキュメントのセクションに並べる題名と URL
DOC_LINKS = (
    (
        "プレビューを見る",
        "https://github.com/shuhei1101/mindstella/blob/develop/docs/guide/プレビューを見る.mark.md",
    ),
    (
        "起動スクリプトで立ち上げる",
        "https://github.com/shuhei1101/mindstella/blob/develop/docs/guide/セットアップ手順-起動スクリプトで立ち上げる.md",
    ),
)

# 冒頭の説明の後ろに書き込む、書き直しとエージェントフローの案内
FLOW_NOTE = (
    "このファイルはワークスペースを開くたびに書き直されます。\n"
    "MindStella のセッションは、起動と再開・コメントの取り込み・記録の使い分けのエージェントフロー"
    "（`mindstella/startup`・`mindstella/on-comment`・`mindstella/record`）に従って記録します。"
)

# 書き込む前に配置する一時ファイルの拡張子（README と同じフォルダに作る）
TEMP_SUFFIX = ".tmp"


def render_readme(root: Path, *, plugin_dir: Path, preview_url: str | None) -> str:
    """1 行目が `README_MARK` で、プレビュー・コマンド・ドキュメントのセクションを持つ README の Markdown を作る。"""
    resolved = root.resolve()
    # コマンドに埋めるパスは、空白などを含んでもそのまま叩けるよう引用する
    folder = shlex.quote(str(resolved))
    launch_script = shlex.quote(str(plugin_dir / LAUNCH_SCRIPT))
    session = shlex.quote(workspace_id_of(resolved))
    # 見出し・短い説明・コマンドの 3 つ組を、起動・接続の順に並べる
    commands = (
        (
            "起動",
            "このフォルダのワークスペースと MindStella のセッションを作り、そのセッションにつなぎます。",
            f"{launch_script} {folder}",
        ),
        (
            "接続",
            "起動中の MindStella のセッションにつなぎ直します。",
            f"tmux attach-session -t ={session}",
        ),
    )
    lines = [
        README_MARK,
        f"# {resolved.name}",
        "",
        "mindstella の話し合いのワークスペースです。記録は `.mindstella/` にあり、プレビューで読みます。",
        FLOW_NOTE,
        "",
        "## プレビュー",
        "",
        # 配っていれば URL、配っていなければ頼み方の案内
        preview_url or PREVIEW_HINT,
        "",
        "URL は起動のたびに変わります。",
        "",
        "## コマンド",
        "",
    ]
    for label, description, command in commands:
        lines += [f"**{label}:**", "", description, "", "```bash", command, "```", ""]
        # 起動の後ろだけ、付けられる引数を並べる
        if label == "起動":
            lines += ["任意の引数:", ""]
            lines += [f"- `{option}`: {summary}" for option, summary in LAUNCH_OPTIONS] + [""]
    lines += ["## ドキュメント", ""]
    lines += [f"- [{title}]({url})" for title, url in DOC_LINKS]
    return "\n".join(lines) + "\n"


def write_readme(
    root: Path, *, preview_url: str | None = None, plugin_dir: Path = PLUGIN_DIR
) -> bool:
    """直下に `README.md` が無いか、自動で書き込んだマーカーで始まるときだけ、今の値で書き込んで真を返却する。"""
    path = root / README_FILE
    # マーカーの無い README は利用者のもの: 書き込まない（UTF-8 で読み込めないファイルも、権限が無く読み込めないファイルも利用者のものとして扱う）
    if path.is_file() and not _is_generated(path):
        return False
    text = render_readme(root, plugin_dir=plugin_dir, preview_url=preview_url)
    # 同じフォルダの一時ファイルに書き込んでから置き換える（同時に書き込まれても壊れたファイルにならない）
    temp = root / f"{README_FILE}.{uuid.uuid4().hex}{TEMP_SUFFIX}"
    try:
        temp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temp, path)
    except OSError as error:
        # 書き込めなかった一時ファイルは残さない
        temp.unlink(missing_ok=True)
        msg = f"書き込めませんでした: {path}（{error.strerror or error}）"
        raise WriteFailedError(msg) from error
    return True


def _is_generated(path: Path) -> bool:
    """README の 1 行目が `README_MARK` か（読み込めない文字コード・読み取りの権限が無い・空のファイルは偽）。"""
    try:
        first_line = path.read_text(encoding="utf-8").partition("\n")[0]
    except (UnicodeDecodeError, OSError):
        return False
    return first_line == README_MARK
