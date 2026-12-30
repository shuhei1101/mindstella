"""直下の README.md の結合テストが使用する、期待する中身の組み立てと、見出しごとの切り出し（インターフェース定義『README の書き出し』の制約「README の中身」）。"""

from __future__ import annotations

import hashlib
import re
import shlex
from typing import TYPE_CHECKING

from workspace_fixtures import REPO_ROOT

if TYPE_CHECKING:
    from pathlib import Path

# README の 1 行目の、自動で書き込んだマーカー
README_MARK = "<!-- mindstella:readme -->"

# 配信していないときにプレビューのセクションへ書き込む行
PREVIEW_HINT = "MindStella のセッションにプレビューを頼むと URL が表示されます。"

# サーバーのプラグインのフォルダ（テストが動かす server.py の 3 つ上）
PLUGIN_DIR = REPO_ROOT / "plugins" / "mindstella"

# セッションの名前の頭と、絶対パスの SHA-256 から取る桁数
SESSION_PREFIX = "mindstella-"
HASH_DIGITS = 6


def session_name_of(root: Path) -> str:
    """MindStella のセッションの tmux のセッションの名前（ワークスペースの ID `mindstella-{フォルダ名}-{ハッシュ}`）を作る。"""
    resolved = root.resolve()
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:HASH_DIGITS]
    name = re.sub(r"[^a-z0-9]+", "-", resolved.name.lower()).strip("-")
    return f"{SESSION_PREFIX}{name}-{digest}" if name else f"{SESSION_PREFIX}{digest}"


def expected_readme(root: Path, *, preview_url: str | None = None) -> str:
    """制約「README の中身」の構造に、プラグインのフォルダ・絶対パス・セッションの名前を埋めた README を作る。"""
    resolved = root.resolve()
    folder = shlex.quote(str(resolved))
    launch = shlex.quote(str(PLUGIN_DIR / "bin" / "mindstella"))
    session = shlex.quote(session_name_of(root))
    return f"""{README_MARK}
# {resolved.name}

mindstella の話し合いのワークスペースです。記録は `.mindstella/` にあり、プレビューで読みます。
このファイルはワークスペースを開くたびに書き直されます。
MindStella のセッションは、起動と再開・コメントの取り込み・記録の使い分けのエージェントフロー（`mindstella/startup`・`mindstella/on-comment`・`mindstella/record`）に従って記録します。

## プレビュー

{preview_url or PREVIEW_HINT}

URL は起動のたびに変わります。

## コマンド

**起動:**

このフォルダのワークスペースと MindStella のセッションを作り、そのセッションにつなぎます。

```bash
{launch} {folder}
```

任意の引数:

- `--flow {{配信元の ID}}#{{文書の ID}}`: 進め方の文書
- `--mcp-config {{ファイル}}`: 追加の MCP の定義
- `--plugin-dir {{フォルダ}}`: 追加のプラグイン（何度でも）

**接続:**

起動中の MindStella のセッションにつなぎ直します。

```bash
tmux attach-session -t ={session}
```

## ドキュメント

- [プレビューを見る](https://github.com/shuhei1101/mindstella/blob/develop/docs/guide/プレビューを見る.mark.md)
- [起動スクリプトで立ち上げる](https://github.com/shuhei1101/mindstella/blob/develop/docs/guide/セットアップ手順-起動スクリプトで立ち上げる.md)
"""


def section_of(text: str, heading: str) -> str:
    """`## ` の見出しから、次の `## ` の見出しの手前までを返却する。"""
    return text.split(f"{heading}\n", 1)[1].split("\n## ", 1)[0]
