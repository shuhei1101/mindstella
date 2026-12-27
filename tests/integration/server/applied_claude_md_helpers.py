"""適用されている CLAUDE.md の結合テストの共通の関数（ホームを一時フォルダにした常駐サーバーと、ファイル・リンク・Git の準備）。"""

from __future__ import annotations

import json
import os
import subprocess
from typing import TYPE_CHECKING

from json_values import as_dicts, as_str
from rule_file_helpers import LOCAL_RULE_FILE
from workspace_fixtures import (
    DEFAULT_TIMESTAMP,
    STATE_SESSION_PATH,
    TEST_SESSION_ID,
    workspace_id_of,
)

from .http_helpers import http_request

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import McpServer, StartServer

# 適用されている CLAUDE.md の一覧のパス（本文は `/{id}` を続ける）
CLAUDE_MD_PATH = "/api/claude-md"

# テストのコミットの作者
GIT_IDENTITY = ("-c", "user.name=test", "-c", "user.email=test@example.com")


class HomeServer:
    """ホームをテストごとの一時フォルダにして起動する常駐サーバー。"""

    def __init__(self, start_server: StartServer, tmp_path: Path) -> None:
        """ホームのフォルダを作る。常駐サーバーは `serve` を呼ぶまで起動しない。"""
        self.home: Path = tmp_path / "home"
        self.home.mkdir()
        self.state_home: Path = tmp_path / "state"
        self._start_server: StartServer = start_server
        self._server: McpServer | None = None

    @property
    def server(self) -> McpServer:
        """起動した常駐サーバー。"""
        assert self._server is not None, "常駐サーバーを起動していません"
        return self._server

    def serve(self, root: Path, *, env: dict[str, str] | None = None) -> str:
        """常駐サーバーを起動し、ワークスペースの配信の URL を返却する。"""
        self._server = self._start_server(extra_env={"HOME": str(self.home), **(env or {})})
        result = self._server.call("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return as_str(result.data["url"])

    def record_config_dir(self, root: Path, config_dir: Path) -> None:
        """MindStella のセッションの記録に、Claude Code の設定のフォルダを書き込む。"""
        path = self.state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root), "session.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "session": TEST_SESSION_ID,
            "status": "stopped",
            "started_at": DEFAULT_TIMESTAMP,
            "claude_config_dir": str(config_dir),
        }
        path.write_text(json.dumps(record), encoding="utf-8")


def write_file(path: Path, text: str = "# 決まり\n") -> Path:
    """フォルダを作り、ファイルへ書き込んで、そのパスを返却する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def link_file(path: Path, target: Path) -> Path:
    """フォルダを作り、`target` を指すリンクを配置して、リンクのパスを返却する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)
    return path


def write_imports(root: Path, count: int) -> None:
    """ワークスペースの直下の CLAUDE.local.md が、count 件のファイルを取り込むようにする。"""
    for number in range(1, count + 1):
        write_file(root / "rules" / f"{number}.md")
    write_file(root / LOCAL_RULE_FILE, "".join(f"@rules/{number}.md\n" for number in range(1, count + 1)))


def git(folder: Path, *args: str) -> str:
    """フォルダで git を呼び、標準出力を返却する。ほかのリポジトリを指す環境変数は引き継がない。"""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    done = subprocess.run(
        ["git", "-C", str(folder), *GIT_IDENTITY, *args], capture_output=True, text=True, check=True, env=env
    )
    return done.stdout


def commit_all(folder: Path) -> None:
    """フォルダを Git のリポジトリにし、今のファイルを全てコミットする。"""
    git(folder, "init", "--quiet")
    git(folder, "add", "--all")
    git(folder, "commit", "--quiet", "--message", "first")


def list_files(url: str) -> list[dict[str, object]]:
    """適用されている CLAUDE.md の一覧を取得する。"""
    result = http_request(url, CLAUDE_MD_PATH)
    assert result.status == 200, result.text
    return as_dicts(result.json()["files"])


def file_at(files: list[dict[str, object]], path: Path) -> dict[str, object]:
    """一覧から、見つけた場所が `path` の 1 件を返却する。"""
    return next(file for file in files if file["path"] == str(path))


def target_of(real: Path) -> str:
    """直下の 2 つを除く CLAUDE.md の、コメントと編集の向け先。"""
    return f"claude-md:{real}"
