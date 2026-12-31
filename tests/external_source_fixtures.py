"""外部の資料の結合テストの共通の関数: 一時のフォルダに作る Git の配信元 ext と、ext を登録した project-index と常駐サーバー。

project-index は、手元のクローンの `project-index serve` を、ext を登録した一時のフォルダの端末の設定で起動する。
同じポートで止めて起動し直せるため、常駐サーバーは project-index が止まっている間も同じポートを指し続ける。
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import IO, TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dicts
from project_index_fixtures import PI_STOP_TIMEOUT_SEC, project_index_command, wait_project_index
from workspace_fixtures import LISTEN_HOST, McpClient, McpServer, free_port

if TYPE_CHECKING:
    from http.client import HTTPResponse
    from pathlib import Path

# 外部の配信元の ID
EXT_SOURCE = "ext"

# 外部の文書のパスと、文書の一覧の名前
EXT_DOC_PATH = "content/scripts/s1.mark.md"
EXT_DOC_NAME = "台本 1"

# develop の外部の文書の本文
EXT_BODY = "# 台本 1\n\n最初の台詞\n"

# HTML の外部の文書のパス・名前・本文
EXT_HTML_PATH = "content/scripts/p1.html"
EXT_HTML_NAME = "ページ 1"
EXT_HTML_BODY = "<h1>ページ 1</h1>\n<p>HTML の台詞</p>\n"

# 変換で表示する 1 ファイル 1 文書の YAML の文書のパス・名前と、変換に失敗する文書のパス
EXT_PROMPT_PATH = "content/prompts/p1.yaml"
EXT_PROMPT_NAME = "プロンプト 1"
EXT_BROKEN_PROMPT_PATH = "content/prompts/broken.yaml"

# 種類が変換を指さない YAML の文書（本文も変換の結果も持たない）のパス
EXT_DATA_PATH = "content/data/d1.yaml"

# 変換のスクリプトのパスと、変換に失敗したときに標準エラーへ出す理由
CONVERTER_PATH = "scripts/convert.py"
CONVERTER_ERROR = "台本の変換に失敗しました"

# 直コミットを許可したブランチ（ワークツリーがある）と、許可していないブランチ（ワークツリーが無い）
DEVELOP = "develop"
FEATURE = "feature"

# 外部の配信元のコミットの作成者
GIT_AUTHOR = (("user.name", "ext-test"), ("user.email", "ext-test@example.invalid"))

# 管理用の YAML のスキーマ（files[] の path・name・description）
FILES_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["files"],
    "properties": {
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["path", "name", "description"],
                "additionalProperties": False,
                "properties": {
                    "path": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
            },
        }
    },
}

# 1 ファイル 1 文書の YAML の文書のスキーマ（id・name・description・text と、変換に失敗させる broken）
YAML_DOC_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["id", "name", "description", "text"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "description": {"type": "string"},
        "text": {"type": "string"},
        "broken": {"type": "boolean"},
    },
}

# 外部の配信元の配信元の設定（develop へ直コミットを許可する。prompts は変換で表示し、data は変換を指さない）
EXT_CONFIG = {
    "version": "3",
    "name": EXT_SOURCE,
    "description": "外部の資料の結合テストの配信元",
    "default_ref": DEVELOP,
    "worktrees": [".claude/worktrees/*"],
    "direct_commit": {"branch": DEVELOP, "kinds": [{"id": "scripts"}, {"id": "prompts"}]},
    "documents": [
        {
            "id": "scripts",
            "title": "台本",
            "paths": ["content/files.yml"],
            "records": "files",
            "body_file": "path",
            "schema": "schemas/files.schema.json",
            "metadata": {"name": "name", "description": "description"},
        },
        {
            "id": "prompts",
            "title": "プロンプト",
            "paths": ["content/prompts/*.yaml"],
            "schema": "schemas/yaml-doc.schema.json",
            "converter": "prompt",
            "metadata": {"name": "name", "description": "description"},
        },
        {
            "id": "data",
            "title": "データ",
            "paths": ["content/data/*.yaml"],
            "schema": "schemas/yaml-doc.schema.json",
            "metadata": {"name": "name", "description": "description"},
        },
    ],
    "converters": [{"id": "prompt", "run": ["python3", CONVERTER_PATH]}],
}

# 1 ファイル 1 文書の YAML の文書（パス → 中身）
EXT_YAML_DOCS = {
    EXT_PROMPT_PATH: {"id": "p1", "name": EXT_PROMPT_NAME, "description": "変換で表示する文書。", "text": "最初の指示"},
    EXT_BROKEN_PROMPT_PATH: {"id": "broken", "name": "壊れたプロンプト", "description": "変換に失敗する文書。", "text": "読めない指示", "broken": True},
    EXT_DATA_PATH: {"id": "d1", "name": "データ 1", "description": "変換を指さない文書。", "text": "値"},
}

# 変換のスクリプト: 標準入力の YAML を見出しとコードブロックの Markdown にし、`broken: true` を持つ文書は終了コード 1 で終わる
CONVERTER_SCRIPT = f"""import sys

text = sys.stdin.read()
if "broken: true" in text:
    print({CONVERTER_ERROR!r}, file=sys.stderr)
    sys.exit(1)
print("# 変換した文書\\n\\n```yaml\\n" + text + "```")
"""


def _failing_converter_script(error: str) -> str:
    """標準エラーへ error を出して失敗する変換のスクリプトを返却する。"""
    return f"import sys\n\nprint({error!r}, file=sys.stderr)\nsys.exit(1)\n"


# 管理用の YAML（Markdown と HTML の外部の文書）
EXT_FILES = {
    "files": [
        {"path": "scripts/s1.mark.md", "name": EXT_DOC_NAME, "description": "外部の資料の文書。"},
        {"path": "scripts/p1.html", "name": EXT_HTML_NAME, "description": "外部の資料の HTML の文書。"},
    ]
}


def _git(cwd: Path, *args: str) -> str:
    """git を呼び、標準出力を返却する。失敗すればテストを止める。"""
    completed = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip()


@dataclass(frozen=True)
class ExternalSource:
    """一時のフォルダに作った Git の配信元 ext（origin のベアリポジトリ・クローン・develop のワークツリー）。"""

    repo: Path
    develop_worktree: Path

    def head(self, branch: str) -> str:
        """ブランチの先頭の commit を返却する。"""
        return _git(self.repo, "rev-parse", f"refs/heads/{branch}")

    def body(self, branch: str = DEVELOP) -> str:
        """ブランチの外部の文書の本文を返却する。"""
        return _git(self.repo, "show", f"{branch}:{EXT_DOC_PATH}") + "\n"

    def commit_body(self, body: str) -> str:
        """develop のワークツリーで外部の文書の本文を書き換えてコミット・プッシュし、commit を返却する。"""
        (self.develop_worktree / EXT_DOC_PATH).write_text(body, encoding="utf-8")
        _git(self.develop_worktree, "commit", "-qam", "台本を書き換える")
        _git(self.develop_worktree, "push", "-q", "origin", DEVELOP)
        return self.head(DEVELOP)

    def remove_doc(self) -> str:
        """develop のワークツリーで外部の文書のファイルと管理用の YAML の行を削除してコミット・プッシュし、commit を返却する。"""
        rows = [row for row in EXT_FILES["files"] if f"content/{row['path']}" != EXT_DOC_PATH]
        files = self.develop_worktree / "content" / "files.yml"
        files.write_text(yaml.safe_dump({"files": rows}, allow_unicode=True), encoding="utf-8")
        (self.develop_worktree / EXT_DOC_PATH).unlink()
        _git(self.develop_worktree, "commit", "-qam", "台本を削除する")
        _git(self.develop_worktree, "push", "-q", "origin", DEVELOP)
        return self.head(DEVELOP)


def create_external_source(base: Path, *, converter_fails: bool = False, converter_error: str = CONVERTER_ERROR) -> ExternalSource:
    """base の下に、develop（直コミットを許可し、ワークツリーがある）と feature（許可していない）を持つ配信元 ext を作る。

    converter_fails が真なら、変換のスクリプトを、どの文書の変換にも converter_error を理由に失敗するスクリプトにする。
    """
    base.mkdir(parents=True)
    _git(base, "init", "-q", "--bare", "-b", "main", "origin.git")
    _git(base, "clone", "-q", "origin.git", "repo")
    repo = base / "repo"
    # project-index の直コミットも同じ作者を使用できるように、配信元の設定に登録する
    for key, value in GIT_AUTHOR:
        _git(repo, "config", key, value)
    _git(repo, "checkout", "-q", "-b", "main")
    (repo / "schemas").mkdir()
    (repo / "schemas" / "files.schema.json").write_text(yaml.safe_dump(FILES_SCHEMA), encoding="utf-8")
    (repo / "content" / "scripts").mkdir(parents=True)
    (repo / "content" / "files.yml").write_text(yaml.safe_dump(EXT_FILES, allow_unicode=True), encoding="utf-8")
    (repo / EXT_DOC_PATH).write_text(EXT_BODY, encoding="utf-8")
    (repo / EXT_HTML_PATH).write_text(EXT_HTML_BODY, encoding="utf-8")
    (repo / "schemas" / "yaml-doc.schema.json").write_text(yaml.safe_dump(YAML_DOC_SCHEMA), encoding="utf-8")
    for doc_path, doc in EXT_YAML_DOCS.items():
        (repo / doc_path).parent.mkdir(parents=True, exist_ok=True)
        (repo / doc_path).write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (repo / CONVERTER_PATH).parent.mkdir()
    (repo / CONVERTER_PATH).write_text(_failing_converter_script(converter_error) if converter_fails else CONVERTER_SCRIPT, encoding="utf-8")
    (repo / "project-index.yaml").write_text(yaml.safe_dump(EXT_CONFIG, allow_unicode=True), encoding="utf-8")
    (repo / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "配信元を作る")
    _git(repo, "push", "-q", "origin", "main")
    # develop と feature: main と同じ中身で作る
    for branch in (DEVELOP, FEATURE):
        _git(repo, "branch", branch, "main")
        _git(repo, "push", "-q", "origin", branch)
    develop_worktree = repo / ".claude" / "worktrees" / DEVELOP
    _git(repo, "worktree", "add", "-q", str(develop_worktree), DEVELOP)
    return ExternalSource(repo=repo, develop_worktree=develop_worktree)


@dataclass
class ExternalWorld:
    """配信元 ext・ext を登録した project-index・その project-index を指す常駐サーバー。"""

    source: ExternalSource
    pi_port: int
    server: McpServer
    _start_pi: Callable[[], None]
    _stop_pi: Callable[[], None]
    pi_running: bool = field(default=True)

    def stop_project_index(self) -> None:
        """project-index を止める（ポートは空いたまま常駐サーバーが指し続ける）。"""
        self._stop_pi()
        self.pi_running = False

    def start_project_index(self) -> None:
        """止めた project-index を同じポートで起動し直す。"""
        self._start_pi()
        self.pi_running = True

    def preview_url(self, root: Path) -> str:
        """常駐サーバーで `preview_url` を呼び、ワークスペースの配信の URL を返却する。"""
        result = self.server.call("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"])

    def _get_json(self, path: str, ref: str) -> dict[str, object]:
        """project-index の読み取り API を ref で呼び、応答の JSON を返却する。"""
        query = urllib.parse.urlencode({"ref": ref})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with cast("HTTPResponse", opener.open(f"http://{LISTEN_HOST}:{self.pi_port}{path}?{query}", timeout=PI_STOP_TIMEOUT_SEC)) as response:
            loaded = cast("dict[str, object]", json.loads(response.read()))
        return loaded

    def doc_row(self, ref: str = DEVELOP, path: str = EXT_DOC_PATH) -> dict[str, object]:
        """project-index の文書の一覧から、外部の文書の行（id・version など）を返却する。"""
        documents = as_dicts(self._get_json(f"/sources/{EXT_SOURCE}/docs", ref)["documents"])
        return next(row for row in documents if (row.get("bodyPath") or row.get("path")) == path)

    def fetch_doc(self, path: str, ref: str = DEVELOP) -> dict[str, object]:
        """project-index の文書の取得で、外部の文書の応答（body・markdown・conversionError など）を返却する。"""
        return self._get_json(f"/sources/{EXT_SOURCE}/docs/{urllib.parse.quote(path)}", ref)

    def file_bytes(self, path: str, ref: str = DEVELOP) -> bytes:
        """ブランチのファイルの中身を返却する。"""
        completed = subprocess.run(
            ["git", "show", f"{ref}:{path}"], cwd=self.source.repo, capture_output=True, check=False
        )
        assert completed.returncode == 0, completed.stderr
        return completed.stdout

    def direct_commit(self, cwd: Path, body: str) -> None:
        """project-index の write_docs で、develop の外部の文書の本文を直コミットで書き換える。cwd は直コミットを呼ぶ作業場所。"""
        row = self.doc_row()
        client = McpClient(f"http://{LISTEN_HOST}:{self.pi_port}/mcp")
        try:
            result = client.call(
                "write_docs",
                source=EXT_SOURCE,
                cwd=str(cwd),
                operations=[{"op": "update", "id": row["id"], "expected_version": row["version"], "set": {"@body": body}}],
                commit={"message": "台本を書き換える", "branch": DEVELOP},
            )
        finally:
            client.close()
        assert result.is_error is False, result.text

    def dry_run_error(self, cwd: Path, ref: str) -> str:
        """project-index の write_docs を、同じ本文・ref への直コミット・dry_run で呼び、断ったエラーの本文を返却する。"""
        row = self.doc_row(ref)
        client = McpClient(f"http://{LISTEN_HOST}:{self.pi_port}/mcp")
        try:
            result = client.call(
                "write_docs",
                source=EXT_SOURCE,
                cwd=str(cwd),
                dry_run=True,
                operations=[{"op": "update", "id": row["id"], "expected_version": row["version"], "set": {"@body": EXT_BODY}}],
                commit={"message": "台本を書き換える", "branch": ref},
            )
        finally:
            client.close()
        assert result.is_error is True, result.text
        return result.text


# ワールドを作る関数（常駐サーバーへ足す環境変数・project-index を起動するか）
type MakeExternalWorld = Callable[..., ExternalWorld]


def _settings(command: Path, source: ExternalSource, base: Path) -> dict[str, object]:
    """ext を登録し、base の下の作業場所から ext へ直コミットを呼べる端末の設定を返却する。"""
    scope = [str(base), f"{base}/**"]
    return {
        "version": "1",
        "clone": str(command.parents[2]),
        "sources": [
            {
                "id": EXT_SOURCE,
                "config": str(source.repo / "project-index.yaml"),
                "scope": {"read": scope},
                "outside_read": True,
                "direct_commit": {"scope": scope},
            }
        ],
        "mindstella": {"allowed_dirs": [str(base)]},
    }


@pytest.fixture
def make_external_world(
    tmp_path: Path, start_server: Callable[..., McpServer]
) -> Iterator[MakeExternalWorld]:
    """配信元 ext を作り、ext を登録した project-index と常駐サーバーを起動する関数を返却し、テストの後で止める。"""
    processes: list[tuple[subprocess.Popen[str], IO[str]]] = []

    def _make(
        *,
        extra_env: dict[str, str] | None = None,
        start_pi: bool = True,
        converter_fails: bool = False,
        converter_error: str = CONVERTER_ERROR,
    ) -> ExternalWorld:
        """ワールドを作る。start_pi が偽なら project-index を起動せずに返却する。converter_fails と converter_error は create_external_source と同じ。"""
        command = project_index_command()
        source = create_external_source(tmp_path / "ext", converter_fails=converter_fails, converter_error=converter_error)
        settings = tmp_path / "pi" / "settings.yaml"
        settings.parent.mkdir()
        settings.write_text(yaml.safe_dump(_settings(command, source, tmp_path), allow_unicode=True), encoding="utf-8")
        port = free_port()

        def _start() -> None:
            """project-index を起動し、待ち受けるまで待つ。"""
            log = (tmp_path / "pi" / "serve.log").open("a", encoding="utf-8")
            process = subprocess.Popen(
                [str(command), "serve"],
                env={
                    **os.environ,
                    "PROJECT_INDEX_CONFIG": str(settings),
                    "PROJECT_INDEX_PORT": str(port),
                    "XDG_STATE_HOME": str(tmp_path / "pi-state"),
                },
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
            )
            processes.append((process, log))
            wait_project_index(port, process)

        def _stop() -> None:
            """起動中の project-index を止める。"""
            process, log = processes.pop()
            process.terminate()
            process.wait(timeout=PI_STOP_TIMEOUT_SEC)
            log.close()

        if start_pi:
            _start()
        server = start_server(extra_env={"PROJECT_INDEX_PORT": str(port), **(extra_env or {})})
        return ExternalWorld(
            source=source, pi_port=port, server=server, _start_pi=_start, _stop_pi=_stop, pi_running=start_pi
        )

    yield _make
    for process, log in processes:
        process.terminate()
        process.wait(timeout=PI_STOP_TIMEOUT_SEC)
        log.close()


def external_item(item_id: str, path: str = EXT_DOC_PATH, *, ref: str = DEVELOP) -> dict[str, object]:
    """配信元 ext の文書を指す外部の資料の行を返却する。"""
    return {
        "id": item_id,
        "title": EXT_DOC_NAME,
        "doc_type": "文書",
        "status": "下書き",
        "external": {"source": EXT_SOURCE, "ref": ref, "path": path},
    }
