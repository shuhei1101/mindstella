"""MindStella の API の結合テストの共通の fixture（project-index の Mock・偽の claude と claude-balancer・専用の tmux・常駐サーバー）。

常駐サーバーは子プロセスで起動し、`PATH` の先頭に偽の `claude`・`claude-balancer` と、
`TMUX_TMPDIR` をテストごとの一時フォルダにした tmux のラッパーを配置する（利用者の tmux のサーバーに触れない）。
状態のフォルダ（`XDG_STATE_HOME`）と mindstella のホームの設定のフォルダ（`XDG_CONFIG_HOME`）もテストごとの一時フォルダにする。fixture は `tests/conftest.py` が読み込む。
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, cast, override

import pytest
import yaml

from json_values import as_dict, as_dicts, as_int, as_str, as_str_or_none
from mdmark_cli_fixtures import write_fake_npm
from workspace_fixtures import (
    LISTEN_HOST,
    PORT_ENV,
    REPO_ROOT,
    McpServer,
    free_port,
    unreachable_port,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from http.client import HTTPResponse

# パッケージ mindstella のソースコードのフォルダ
SOURCE_DIR = REPO_ROOT / "plugins" / "mindstella" / "src"

# MindStella のセッションのフック
HOOK_SCRIPT = REPO_ROOT / "plugins" / "mindstella" / "entrypoints" / "session_hook.py"

# テストが起動した常駐サーバーを、pytest が無くなったら止める見張り
WATCHDOG_SCRIPT = Path(__file__).resolve().parent / "server_watchdog.py"

# 偽のコマンドのほかに常駐サーバーへ見せる PATH（利用者の `~/.local/bin` の claude・claude-balancer を見せない）
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"

# 常駐サーバーが貼り付けに使用する tmux のバッファーの名前の先頭
PASTE_BUFFER_PREFIX = "mindstella-"

# 起動の後に常駐サーバーが貼る最初の入力
FIRST_INPUT = "[mindstella] MindStella のセッションを起動しました"

# 待つ上限秒数と確認する間隔
WAIT_SEC = 30.0
POLL_SEC = 0.1

# HTTP の 1 回を打ち切る秒数（MindStella のセッションの準備を待つ上限より長く）
HTTP_TIMEOUT_SEC = 240.0

# 偽の Claude Code（引数と環境変数と、起動した時点の CLAUDE.md のリンクの向き先を記録し、入力を受けるたびに、モードに応じて応答の始まりと終わりのフックを叩く）
# 時刻は、端末の時計の巻き戻りの影響を受けない `time.monotonic()` で記録する
# 本物と同じく、`OTEL_` で始まる環境変数をフックに引き継がない
FAKE_CLAUDE = """#!{python}
import json, os, subprocess, sys, threading, time
record = {record!r}
hook = {hook!r}
pid = os.getpid()
mode_file = os.path.join(record, "claude-mode")
mode = open(mode_file).read().strip() if os.path.exists(mode_file) else "normal"
names = [name for name in os.environ if name.startswith("MINDSTELLA_") or name in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS")]
with open(os.path.join(record, "claude-%d.json" % pid), "w") as stream:
    link = os.readlink("CLAUDE.md") if os.path.islink("CLAUDE.md") else None
    json.dump({{"args": sys.argv[1:], "env": {{name: os.environ[name] for name in names}}, "pid": pid, "claude_md_link": link}}, stream)

def send(event, **extra):
    body = {{"session_id": "c-%d" % pid}}
    body.update(extra)
    env = {{name: value for name, value in os.environ.items() if not name.startswith("OTEL_")}}
    subprocess.run([sys.executable, hook, event], input=json.dumps(body), text=True, check=False, env=env)

def stop(tasks=()):
    send("stop", background_tasks=list(tasks), session_crons=[], stop_hook_active=False)

def note(name):
    # 書き込みの途中の空のファイルを参照させないよう、別の名前で書き込んでから置き換える
    waiting = os.path.join(record, "writing-%s-%d" % (name, pid))
    with open(waiting, "w") as stream:
        stream.write(repr(time.monotonic()))
    os.replace(waiting, os.path.join(record, "%s-%d" % (name, pid)))

if mode.startswith("exit:"):
    sys.exit(int(mode.split(":", 1)[1]))
# 2 回目からの起動で、SessionStart を決めた秒数だけ遅らせる
if mode.startswith("restart_late:") and len([name for name in os.listdir(record) if name.startswith("claude-") and name.endswith(".json") and name != "claude-%d.json" % pid]) >= 1:
    time.sleep(float(mode.split(":")[1]))
if mode != "no_hook":
    send("session-start", source="startup")

def respond():
    # 応答の秒数を決めた動き。`/exit` を受けた時刻を遅らせないよう、別のスレッドで動かす
    seconds = [float(value) for value in mode.split(":")[1:]]
    if mode.startswith("responding_late"):
        time.sleep(seconds.pop(0))
    send("prompt-submit")
    if not seconds:
        return
    time.sleep(seconds[0])
    note("stop")
    # 応答を終えた後も、バックグラウンドタスクが動き続ける
    if mode.startswith("responding_background"):
        stop([{{"id": "T1", "type": "shell", "status": "running", "description": "テストを実行する"}}])
    else:
        stop()
    # 応答を終えた直後に SessionEnd を送らずにプロセスが無くなる
    if mode.startswith("responding_then_exit"):
        os._exit(0)

responded = False
for line in sys.stdin:
    with open(os.path.join(record, "input-%d.log" % pid), "a") as stream:
        stream.write("%r %s\\n" % (time.monotonic(), line.rstrip("\\n")))
    if line.strip() == "/exit":
        note("exit")
        # SessionEnd のフックが届かないまま終わる
        if mode != "exit_without_end":
            send("session-end", reason="prompt_input_exit")
            note("ended")
        # SessionEnd のフックが届いた後も、決めた秒数だけプロセスが残る
        if mode.startswith("exit_late:"):
            time.sleep(float(mode.split(":")[1]))
        sys.exit(0)
    if mode.startswith("responding"):
        if not responded:
            responded = True
            threading.Thread(target=respond, daemon=True).start()
    elif mode != "no_hook":
        # 入力にすぐ応答し終える
        send("prompt-submit")
        stop()
        note("answered")
"""

# 偽の claude-balancer（受けた引数を記録し、`claude-balancer-exit` があれば理由を書き込んでその終了コードで終わる。
# `claude-balancer-account-exit` があれば、`--account` を受けたときだけ同じく終わる（2 つ目の値があれば、`--account` がその値のときだけ）。
# `--account` を受けたら、その値を `CLAUDE_CONFIG_DIR` に入れて `--` の後のコマンドを実行する。
# `claude-balancer-accounts` があれば、n 回目の exec で空白区切りの n 番目（足りなければ最後）のアカウント名を、
# 本物の exec と同じく、パーセントエンコードして `OTEL_RESOURCE_ATTRIBUTES` の `claude_balancer.account` に入れる）
FAKE_BALANCER = """#!{python}
import json, os, sys, urllib.parse
record = {record!r}
calls = os.path.join(record, "balancer.jsonl")
with open(calls, "a") as stream:
    stream.write(json.dumps(sys.argv[1:]) + "\\n")
separator = sys.argv.index("--")
exit_file = os.path.join(record, "claude-balancer-exit")
account_exit_file = os.path.join(record, "claude-balancer-account-exit")
if os.path.exists(account_exit_file) and "--account" in sys.argv[:separator]:
    only = open(account_exit_file).read().split()[1:]
    if not only or sys.argv[sys.argv.index("--account") + 1] in only:
        exit_file = account_exit_file
if os.path.exists(exit_file):
    sys.stderr.write("claude-balancer: 借りられるアカウントがありません\\n")
    sys.exit(int(open(exit_file).read().split()[0]))
if "--account" in sys.argv[:separator]:
    os.environ["CLAUDE_CONFIG_DIR"] = sys.argv[sys.argv.index("--account") + 1]
accounts_file = os.path.join(record, "claude-balancer-accounts")
if os.path.exists(accounts_file):
    names = open(accounts_file).read().split()
    count = len(open(calls).read().splitlines())
    os.environ["OTEL_RESOURCE_ATTRIBUTES"] = "claude_balancer.account=" + urllib.parse.quote(names[min(count, len(names)) - 1], safe="")
rest = sys.argv[separator + 1:]
os.execvp(rest[0], rest)
"""

# 本物の tmux を、呼び出し元の `TMUX` を除外して呼ぶラッパー（ソケットは `TMUX_TMPDIR` の下の既定の名前）
TMUX_WRAPPER = """#!/bin/sh
unset TMUX TMUX_PANE
exec {tmux} -u "$@"
"""


class FakeProjectIndex:
    """project-index の端末の設定の API と読み取り API の Mock。受けた要求を記録する。"""

    def __init__(self, root: Path, allowed: list[Path]) -> None:
        """許可するフォルダを書き込んだ端末の設定のファイルを作り、空きポートで待ち受ける。"""
        self.settings_path = root / "pi-settings.yaml"
        self.allowed = allowed
        self.rows: dict[str, dict[str, object]] = {}
        self.save()
        self.docs: dict[str, list[dict[str, str]]] = {}
        self.version = 1
        self.requests: list[tuple[str, str, object]] = []
        self.settings_get_status: int | None = None
        self.post_status: int | None = None
        self.patch_delay_sec = 0.0
        self.patch_status: int | None = None
        self.delete_status: int | None = None
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            """要求を記録して回答する。"""

            def _body(self) -> object:
                """JSON の本文を読み込む。"""
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                return cast("object", json.loads(raw)) if raw else None

            def _send(self, status: int, payload: object) -> None:
                """JSON を返却する。"""
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                """端末の設定・文書の一覧・文書を返却する。"""
                fake.requests.append(("GET", self.path, None))
                status, payload = fake.get(self.path)
                self._send(status, payload)

            def do_POST(self) -> None:
                """配信元の行を追加する。"""
                body = self._body()
                fake.requests.append(("POST", self.path, body))
                status, payload = fake.post(body)
                self._send(status, payload)

            def do_PATCH(self) -> None:
                """配信元の行を変える。"""
                body = self._body()
                fake.requests.append(("PATCH", self.path, body))
                status, payload = fake.patch(self.path, body)
                self._send(status, payload)

            def do_DELETE(self) -> None:
                """配信元の行を削除する。"""
                fake.requests.append(("DELETE", self.path, None))
                status, payload = fake.delete(self.path)
                self._send(status, payload)

            def do_PUT(self) -> None:
                """端末の設定の配信元の行を丸ごと置き換え、全ての配信元を再読み込みしたことにする。"""
                body = self._body()
                fake.requests.append(("PUT", self.path, body))
                status, payload = fake.put(body)
                self._send(status, payload)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """記録を出さない。"""

        self.server = ThreadingHTTPServer((LISTEN_HOST, 0), Handler)
        self.port = int(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def get(self, path: str) -> tuple[int, object]:
        """GET の応答を作る。"""
        parsed = urllib.parse.urlsplit(path)
        parts = [urllib.parse.unquote(part) for part in parsed.path.strip("/").split("/")]
        with self._lock:
            if parsed.path == "/settings/sources" and self.settings_get_status is not None:
                return self.settings_get_status, {"error": "settings unavailable"}
            if parsed.path == "/settings/sources":
                return 200, {
                    "settingsPath": str(self.settings_path),
                    "sources": [dict(row) for row in self.rows.values()],
                    "version": str(self.version),
                    "warnings": [],
                }
            # /sources/{source}/docs と /sources/{source}/docs/{path}?id=
            if parts[:1] == ["sources"] and len(parts) >= 3 and parts[2] == "docs":
                docs = self.docs.get(parts[1])
                if docs is None:
                    return 404, {"missing": "source"}
                if len(parts) == 3:
                    return 200, {"ref": "develop", "documents": docs}
                doc_path = "/".join(parts[3:])
                doc_id = urllib.parse.parse_qs(parsed.query).get("id", [""])[0]
                found = any(doc["path"] == doc_path and doc["id"] == doc_id for doc in docs)
                return (200, {"id": doc_id}) if found else (404, {"missing": "doc"})
        return 404, {}

    def post(self, body: object) -> tuple[int, object]:
        """行を追加する。`post_status` があればその応答だけを返却する。`expectedVersion` が無ければ 400、古ければ 409。"""
        if self.post_status is not None:
            return self.post_status, {"detail": "Mock の失敗"}
        if "expectedVersion" not in as_dict(body):
            return 400, {"detail": "expectedVersion がありません"}
        row = as_dict(as_dict(body)["source"])
        with self._lock:
            if as_dict(body)["expectedVersion"] != str(self.version):
                return 409, {"current": str(self.version)}
            if row["id"] in self.rows:
                stored = self.rows[as_str(row["id"])]
                same = stored["config"] == [row["config"]] and stored["scope"] == row["scope"]
                return 409, {"result": "exists", "same": same}
            self.rows[as_str(row["id"])] = {
                "id": row["id"],
                "config": [row["config"]],
                "scope": row["scope"],
                "outsideRead": row.get("outside_read", True),
                "status": "not_served",
            }
            self.version += 1
            self.save()
        return 201, {"result": "added"}

    def patch(self, path: str, body: object) -> tuple[int, object]:
        """行のキーを変える。バージョンが古ければ 409。"""
        if self.patch_delay_sec:
            time.sleep(self.patch_delay_sec)
        if self.patch_status is not None:
            return self.patch_status, {"detail": "Mock の失敗"}
        source_id = urllib.parse.unquote(path.rsplit("/", 1)[1])
        with self._lock:
            if as_dict(body).get("expectedVersion") != str(self.version):
                return 409, {"current": str(self.version)}
            row = self.rows.get(source_id)
            if row is None:
                return 404, {}
            changes = as_dict(as_dict(body)["source"])
            if "outside_read" in changes:
                row["outsideRead"] = changes["outside_read"]
            if "config" in changes:
                row["config"] = [changes["config"]]
            if "scope" in changes:
                row["scope"] = changes["scope"]
            self.version += 1
            self.save()
        return 200, {"version": str(self.version)}

    def delete(self, path: str) -> tuple[int, object]:
        """行を削除する。`delete_status` があればその応答だけを返却する。バージョンが古ければ 409、行が無ければ 404。"""
        if self.delete_status is not None:
            return self.delete_status, {"detail": "Mock の失敗"}
        parsed = urllib.parse.urlsplit(path)
        source_id = urllib.parse.unquote(parsed.path.rsplit("/", 1)[1])
        expected = urllib.parse.parse_qs(parsed.query).get("expectedVersion", [""])[0]
        with self._lock:
            if expected != str(self.version):
                return 409, {"current": str(self.version)}
            if source_id not in self.rows:
                return 404, {}
            del self.rows[source_id]
            self.version += 1
            self.save()
        return 200, {"version": str(self.version)}

    def put(self, body: object) -> tuple[int, object]:
        """行を丸ごと受ける（行は変えない）。`direct_commit.on_conflict` を持つ行があれば 422、バージョンが古ければ 409。"""
        rows = [row for row in as_dicts(as_dict(body)["sources"])]
        if any("on_conflict" in as_dict(row.get("direct_commit") or {}) for row in rows):
            return 422, {"detail": "direct_commit.on_conflict は変えられません"}
        with self._lock:
            if as_dict(body).get("expectedVersion") != str(self.version):
                return 409, {"current": str(self.version)}
            self.version += 1
        return 200, {"version": str(self.version)}

    def save(self) -> None:
        """端末の設定のファイルに、許可するフォルダと行（ファイルの構造の snake_case）を書き込む。"""
        sources = [
            {
                "id": row["id"],
                "config": row["config"],
                "scope": row["scope"],
                "outside_read": row["outsideRead"],
                # 直コミットの設定は、持つ行だけに書き込む
                **({"direct_commit": row["directCommit"]} if "directCommit" in row else {}),
            }
            for row in self.rows.values()
        ]
        self.settings_path.write_text(
            yaml.safe_dump(
                {
                    "mindstella": {"allowed_dirs": [str(path) for path in self.allowed]},
                    "sources": sources,
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )

    def changes(self) -> list[tuple[str, str, object]]:
        """行を変える要求（POST・PATCH・DELETE）だけを返却する。"""
        return [request for request in self.requests if request[0] in ("POST", "PATCH", "DELETE")]

    def close(self) -> None:
        """待ち受けを閉じる。"""
        self.server.shutdown()
        self.server.server_close()


@dataclass
class SessionWorld:
    """MindStella の API の結合テストの環境。"""

    root: Path
    allowed: Path
    tools_dir: Path
    record_dir: Path
    tmux_tmpdir: Path
    state_root: Path
    real_tmux: str
    pi: FakeProjectIndex
    servers: list[McpServer] = field(default_factory=list)
    port: int = 0
    # MindStella のセッションを作った後に、偽の Claude Code が最初の入力に応答し終えるまで待つか
    waits_first_answer: bool = True

    def server_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """常駐サーバーに引き渡す環境変数（呼び出し元の `TMUX` を引き渡さない）。"""
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("TMUX", "TMUX_PANE", "PATH") and not key.startswith("MINDSTELLA_")
        }
        env.update(
            {
                "PATH": f"{self.tools_dir}:{SYSTEM_PATH}",
                "PYTHONUTF8": "1",
                "TMUX_TMPDIR": str(self.tmux_tmpdir),
                "XDG_STATE_HOME": str(self.state_root.parent),
                "XDG_CONFIG_HOME": str(self.root / "config"),
                "PROJECT_INDEX_PORT": str(self.pi.port),
                "PROJECT_INDEX_CONFIG": str(self.pi.settings_path),
            }
        )
        return {**env, **(extra or {})}

    def start(self, extra_env: dict[str, str] | None = None) -> McpServer:
        """常駐サーバーを子プロセスで起動する。extra_env にポートが無ければ、空きポートで待ち受ける。"""
        env = self.server_env(extra_env)
        env.setdefault(PORT_ENV, str(free_port()))
        server = McpServer(python=sys.executable, env=env, cwd=self.root)
        self.servers.append(server)
        self.port = server.port
        return server

    def api(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        host: str | None = None,
        origin: str | None = None,
    ) -> tuple[int, dict[str, object]]:
        """MindStella の API を呼び、ステータスと JSON の本文を返却する。"""
        headers = {"Content-Type": "application/json", "Host": host or f"127.0.0.1:{self.port}"}
        if origin is not None:
            headers["Origin"] = origin
        request = urllib.request.Request(
            f"http://{LISTEN_HOST}:{self.port}{urllib.parse.quote(path, safe='/?=&')}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers=headers,
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with cast("HTTPResponse", opener.open(request, timeout=HTTP_TIMEOUT_SEC)) as response:
                return response.status, as_dict(cast("object", json.loads(response.read() or b"{}")))
        except urllib.error.HTTPError as error:
            return error.code, as_dict(cast("object", json.loads(error.read() or b"{}")))

    def folder(self, name: str = "家計簿") -> Path:
        """許可するフォルダの下のフォルダの絶対パス（作らない）。"""
        return self.allowed / name

    def create_workspace(self, name: str = "家計簿", **body: object) -> dict[str, object]:
        """ワークスペースを作り、応答を返却する。"""
        status, payload = self.api(
            "POST", "/workspaces", {"folder": str(self.folder(name)), **body}
        )
        assert status in (200, 201), payload
        return payload

    def create_session(self, workspace_id: str, **body: object) -> tuple[int, dict[str, object]]:
        """MindStella のセッションを作る。応答の途中にしないモードなら、最初の入力に応答し終えるまで待つ。"""
        status, created = self.api("POST", f"/workspaces/{workspace_id}/sessions", body or None)
        if status == 201 and self.waits_first_answer and not self._claude_mode().startswith("responding"):
            session = self.read_session(workspace_id)
            assert session is not None
            pid = as_str(session["claude_session_id"]).removeprefix("c-")
            wait_until(lambda: (self.record_dir / f"answered-{pid}").exists())
        return status, created

    def tmux(self, *args: str) -> subprocess.CompletedProcess[str]:
        """テストの tmux のサーバーを呼ぶ。"""
        return subprocess.run(
            [str(self.tools_dir / "tmux"), *args],
            env={"TMUX_TMPDIR": str(self.tmux_tmpdir), "PATH": SYSTEM_PATH, "HOME": str(self.root)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def sessions(self) -> list[str]:
        """tmux のセッションの名前の一覧（サーバーが無ければ空）。"""
        listed = self.tmux("list-sessions", "-F", "#{session_name}")
        return listed.stdout.split() if listed.returncode == 0 else []

    def pane_text(self, workspace_id: str) -> str:
        """ペインの表示を返却する。"""
        return self.tmux("capture-pane", "-p", "-t", f"={workspace_id}").stdout

    def session_file(self, workspace_id: str) -> Path:
        """状態のフォルダの session.json のパス。"""
        return self.state_root / "workspaces" / workspace_id / "session.json"

    def read_session(self, workspace_id: str) -> dict[str, object] | None:
        """session.json を読み込む。"""
        path = self.session_file(workspace_id)
        return as_dict(cast("object", json.loads(path.read_text(encoding="utf-8")))) if path.exists() else None

    def write_session(self, workspace_id: str, **values: object) -> dict[str, object]:
        """session.json を書き込む。"""
        data: dict[str, object] = {
            "session": "S-0123456789ab",
            "status": "running",
            "started_at": "2026-11-15T00:00:00+00:00",
            "claude_session_id": "c-1",
            "pane": f"{workspace_id}:0.0",
            "socket": None,
            "pid": None,
            "pid_started_at": None,
            "responding": False,
            "pending_write": False,
            "close_pending": False,
            "last_error": None,
        }
        data.update(values)
        path = self.session_file(workspace_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return data

    def stop_until_ended(self, workspace_id: str, session_id: str) -> None:
        """停止を依頼し、SessionEnd のフックが常駐サーバーに届くまで待つ（動きが exit_late なら、プロセスは残っている）。"""
        status, body = self.api("DELETE", f"/workspaces/{workspace_id}/sessions/{session_id}")
        assert (status, body["status"]) == (202, "stopping"), body
        wait_until(lambda: self.noted("ended"))

    def restart_until_launched(self, workspace_id: str, session_id: str) -> None:
        """再起動を依頼し、2 回目の `exec` を受けるまで待つ（動きが restart_late なら、SessionStart はまだ届かない）。"""
        status, body = self.api("POST", f"/workspaces/{workspace_id}/sessions/{session_id}/restart")
        assert (status, body["status"]) == (202, "restarting"), body
        wait_until(lambda: len(self.balancer_calls()) == 2)

    def _claude_mode(self) -> str:
        """偽の Claude Code の動きを返却する（決めていなければ normal）。"""
        path = self.record_dir / "claude-mode"
        return path.read_text(encoding="utf-8") if path.exists() else "normal"

    def set_claude_mode(self, mode: str) -> None:
        """偽の Claude Code の動きを決める。

        normal・no_hook・exit:{N}・exit_without_end は、入力にすぐ応答し終える（no_hook はフックを叩かない）。
        responding・responding:{秒}・responding_then_exit:{秒} は、最初の入力から応答の途中になり、秒があればその後に終える。
        responding_late:{秒}:{秒} は、最初の入力から 1 つ目の秒の後に応答を始め、2 つ目の秒の後に終える。
        responding_background:{秒} は、responding:{秒} と同じで、バックグラウンドタスク 1 件を残して終える。
        exit_late:{秒} は、`/exit` を受けて SessionEnd のフックを叩いた後も、秒の間プロセスを残す。
        restart_late:{秒} は、2 回目からの起動で SessionStart のフックを叩くのを秒だけ遅らせる。
        """
        (self.record_dir / "claude-mode").write_text(mode, encoding="utf-8")

    def set_balancer_exit(self, code: int) -> None:
        """偽の claude-balancer を、借りられないときと同じく終わらせる。"""
        (self.record_dir / "claude-balancer-exit").write_text(str(code), encoding="utf-8")

    def set_balancer_account_exit(self, code: int, account: Path | None = None) -> None:
        """偽の claude-balancer を、`--account` を受けたときだけ借りられないときと同じく終わらせる。

        account があれば、`--account` がそのフォルダのときだけ終わらせる。
        """
        text = str(code) if account is None else f"{code} {account}"
        (self.record_dir / "claude-balancer-account-exit").write_text(text, encoding="utf-8")

    def set_balancer_accounts(self, *names: str) -> None:
        """偽の claude-balancer が exec ごとに貸すアカウント名を、貸す順に決める。"""
        (self.record_dir / "claude-balancer-accounts").write_text(" ".join(names), encoding="utf-8")

    def write_account(self, workspace_id: str, account: str | None) -> None:
        """状態のフォルダの account.json に、アカウントの指定を書き込む。"""
        path = self.state_root / "workspaces" / workspace_id / "account.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"specified_account": account, "updated_at": "2026-11-15T00:00:00+00:00"}),
            encoding="utf-8",
        )

    def read_account(self, workspace_id: str) -> str | None:
        """状態のフォルダの account.json の指定を読み込む（無ければ None）。"""
        path = self.state_root / "workspaces" / workspace_id / "account.json"
        if not path.exists():
            return None
        return as_str_or_none(as_dict(cast("object", json.loads(path.read_text(encoding="utf-8"))))["specified_account"])

    def write_home_settings(self, text: str) -> Path:
        """mindstella のホームの設定（`XDG_CONFIG_HOME/mindstella/settings.yaml`）を書き込む。"""
        path = self.root / "config" / "mindstella" / "settings.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def remove_balancer(self) -> None:
        """`PATH` から claude-balancer を除外する。"""
        (self.tools_dir / "claude-balancer").unlink()

    def claude_records(self) -> list[dict[str, object]]:
        """偽の Claude Code が記録した起動の引数と環境変数。"""
        return [
            as_dict(cast("object", json.loads(path.read_text(encoding="utf-8"))))
            for path in sorted(self.record_dir.glob("claude-*.json"))
        ]

    def balancer_calls(self) -> list[list[str]]:
        """偽の claude-balancer が受けた引数。"""
        path = self.record_dir / "balancer.jsonl"
        if not path.exists():
            return []
        return [cast("list[str]", json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines()]

    def inputs(self) -> list[str]:
        """偽の Claude Code が受けた入力の行。"""
        lines: list[str] = []
        for path in sorted(self.record_dir.glob("input-*.log")):
            lines += [
                line.split(" ", 1)[1] for line in path.read_text(encoding="utf-8").splitlines()
            ]
        return lines

    def inputs_of(self, workspace_id: str) -> list[list[str]]:
        """ワークスペースで起動した偽の Claude Code が受けた入力の行を、起動した順に、プロセスごとに返却する。"""
        started = [
            path
            for path in sorted(self.record_dir.glob("claude-*.json"), key=lambda path: path.stat().st_mtime_ns)
            if as_dict(as_dict(cast("object", json.loads(path.read_text(encoding="utf-8"))))["env"])["MINDSTELLA_WORKSPACE"]
            == workspace_id
        ]
        logs = [self.record_dir / f"input-{path.stem.removeprefix('claude-')}.log" for path in started]
        return [
            [line.split(" ", 1)[1] for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
            for log in logs
        ]

    def paste_buffers(self) -> list[str]:
        """tmux に残っている、常駐サーバーの貼り付け用のバッファーの名前。"""
        listed = self.tmux("list-buffers", "-F", "#{buffer_name}")
        return [name for name in listed.stdout.split() if name.startswith(PASTE_BUFFER_PREFIX)]

    def request_together(self, *requests: tuple[str, str]) -> list[tuple[int, dict[str, object]]]:
        """メソッドとパスの組を全て同時に送信し、引き渡した順に応答を返却する。"""
        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            sent = [pool.submit(self.api, method, path) for method, path in requests]
            return [future.result() for future in sent]

    def noted(self, name: str) -> dict[int, float]:
        """偽の Claude Code が記録した時刻（stop・exit・ended（SessionEnd のフックを叩き終えた時刻）。巻き戻らない時計の秒）を、プロセスの PID ごとに返却する。"""
        return {
            int(path.name.rsplit("-", 1)[1]): float(path.read_text(encoding="utf-8"))
            for path in self.record_dir.glob(f"{name}-*")
        }

    def wait_exit_after_stop(self, timeout: float = WAIT_SEC) -> tuple[float | None, float]:
        """最初に `/exit` を受けた偽の Claude Code の、応答を終えた時刻（終えていなければ None）と、`/exit` を受けた時刻を返却する。"""
        exits = wait_until(lambda: self.noted("exit"), timeout=timeout)
        pid = min(exits, key=lambda key: exits[key])
        return self.noted("stop").get(pid), exits[pid]

    def alive_claude_pids(self) -> list[int]:
        """記録した偽の Claude Code のうち、動いているプロセスの PID。"""
        pids = [int(as_int(record["pid"])) for record in self.claude_records()]
        return [pid for pid in pids if Path(f"/proc/{pid}").exists()]

    def cleanup(self) -> None:
        """常駐サーバー・tmux のセッション・偽の Claude Code を止める。"""
        for server in self.servers:
            server.stop()
        # tmux のセッションを名前で 1 つずつ落とす（最後のセッションが落ちるとテストの tmux のサーバーも終わる）
        for name in self.sessions():
            self.tmux("kill-session", "-t", f"={name}")
        for pid in self.alive_claude_pids():
            # 確認した後に自分で終わったプロセスは送信せずに済ませる
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                continue
        self.pi.close()
        shutil.rmtree(self.tmux_tmpdir, ignore_errors=True)


@dataclass
class FakeBalancerApi:
    """claude-balancer の常駐の `GET /accounts` の Mock。受けた要求のクエリを含むパスを記録し、決めた accounts を返却する。"""

    accounts: list[dict[str, object]] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)
    server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        """待ち受けの URL。"""
        assert self.server is not None
        return f"http://{LISTEN_HOST}:{self.server.server_address[1]}"

    def start(self) -> None:
        """空きポートで待ち受ける。"""
        fake = self

        class Handler(BaseHTTPRequestHandler):
            """要求を記録して応答する。"""

            def do_GET(self) -> None:
                """クエリを含むパスを記録し、`/accounts` なら accounts を返却する。"""
                fake.requests.append(self.path)
                if urllib.parse.urlsplit(self.path).path != "/accounts":
                    self.send_response(404)
                    self.end_headers()
                    return
                payload = json.dumps({"accounts": fake.accounts}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """要求ごとの記録を出さない。"""

        self.server = ThreadingHTTPServer((LISTEN_HOST, 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        """待ち受けを止める。"""
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()


@pytest.fixture
def balancer_api() -> Iterator[FakeBalancerApi]:
    """claude-balancer の常駐の Mock を起動し、テストの後で閉じる。"""
    fake = FakeBalancerApi()
    fake.start()
    yield fake
    fake.close()


def wait_until[T](condition: Callable[[], T | None], timeout: float = WAIT_SEC) -> T:
    """condition が真の値を返却するまで待ち、その値を返却する。上限を過ぎたらテストを止める。"""
    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        assert time.monotonic() < deadline, "待っている状態になりません"
        time.sleep(POLL_SEC)


def _write_script(path: Path, text: str) -> None:
    """実行できるスクリプトを書き込む。"""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def session_world(tmp_path: Path) -> Iterator[SessionWorld]:
    """project-index の Mock・偽の claude と claude-balancer・専用の tmux を用意し、テストの後で全て止める。"""
    real_tmux = shutil.which("tmux")
    if real_tmux is None:
        pytest.skip("tmux が無い")
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    record_dir = tmp_path / "records"
    record_dir.mkdir()
    state_home = tmp_path / "state"
    # ソケットのパスが長いとつながらないため、短い一時フォルダに配置する
    tmux_tmpdir = Path(tempfile.mkdtemp(prefix="mss", dir="/tmp"))
    python = shutil.which("python3", path=SYSTEM_PATH) or sys.executable
    _write_script(
        tools_dir / "claude",
        FAKE_CLAUDE.format(python=python, record=str(record_dir), hook=str(HOOK_SCRIPT)),
    )
    _write_script(
        tools_dir / "claude-balancer", FAKE_BALANCER.format(python=python, record=str(record_dir))
    )
    _write_script(tools_dir / "tmux", TMUX_WRAPPER.format(tmux=real_tmux))
    # `commit` の本文の点検が、実際の npm から mdmark の CLI を取得しないようにする
    write_fake_npm(tools_dir)
    world = SessionWorld(
        root=tmp_path,
        allowed=allowed,
        tools_dir=tools_dir,
        record_dir=record_dir,
        tmux_tmpdir=tmux_tmpdir,
        state_root=state_home / "mindstella",
        real_tmux=real_tmux,
        pi=FakeProjectIndex(tmp_path, [allowed]),
    )
    yield world
    world.cleanup()


# systemctl の Mock（`--user` の引数を記録し、ユニットのファイルの ExecStart・Environment= で常駐サーバーを起動・停止する。
# 起動した常駐サーバーは、pytest が後片付けの前に終わっても残らないよう見張りを付ける）
FAKE_SYSTEMCTL = """#!{python}
import json, os, shlex, signal, subprocess, sys, time
record = {record!r}
args = sys.argv[1:]
if args[:1] == ["--user"]:
    args = args[1:]
with open(os.path.join(record, "systemctl.jsonl"), "a") as stream:
    stream.write(json.dumps(args) + "\\n")
pid_file = os.path.join(record, "unit.pid")
hold_file = os.path.join(record, "hold-restart")
overwrite_file = os.path.join(record, "overwrite.json")

def unit_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ["HOME"], ".config")
    return os.path.join(base, "systemd", "user", "mindstella.service")

def read_pid():
    return int(open(pid_file).read()) if os.path.exists(pid_file) else None

def alive():
    pid = read_pid()
    return pid is not None and os.path.exists("/proc/%d" % pid) and "zombie" not in open("/proc/%d/status" % pid).read()

def stop():
    pid = read_pid()
    if pid is not None and alive():
        os.kill(pid, signal.SIGTERM)
        deadline = time.time() + 10
        while alive() and time.time() < deadline:
            time.sleep(0.1)

def start():
    command, env, log, log_mode = None, {{}}, None, "ab"
    for line in open(unit_path()).read().splitlines():
        key, _, value = line.partition("=")
        if key == "ExecStart":
            command = shlex.split(value)
        elif key == "Environment":
            name, _, item = shlex.split(value)[0].partition("=")
            env[name] = item
        elif key == "StandardOutput":
            kind, _, log = value.partition(":")
            log_mode = "wb" if kind == "truncate" else "ab"
    env.setdefault("PATH", "/usr/bin:/bin")
    env.setdefault("PROJECT_INDEX_PORT", {project_index_port!r})
    env["HOME"] = os.environ["HOME"]
    os.makedirs(os.path.dirname(log), exist_ok=True)
    process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=open(log, log_mode), stderr=subprocess.STDOUT, start_new_session=True, cwd=os.environ["HOME"])
    open(pid_file, "w").write(str(process.pid))
    subprocess.Popen([sys.executable, {watchdog!r}, str({pytest_pid}), str(process.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

def overwrite():
    # 更新前の起動フックの代わりに、決めた回数だけ起動の前にユニットを書き換え、起動の終了コードを返却する
    if not os.path.exists(overwrite_file):
        return 0
    plan = json.load(open(overwrite_file))
    if plan["times"] <= 0:
        return 0
    plan["times"] -= 1
    with open(overwrite_file, "w") as stream:
        json.dump(plan, stream)
    with open(unit_path(), "w") as stream:
        stream.write(plan["text"])
    return plan["code"]

name = args[0] if args else ""
if name == "show-environment":
    sys.exit(0)
if name in ("daemon-reload", "reset-failed"):
    sys.exit(0)
if name == "start":
    code = overwrite()
    if not alive():
        start()
    sys.exit(code)
if name == "restart":
    stop()
    # テストが合図するまで、止めたまま起動を待つ
    deadline = time.time() + 30
    while os.path.exists(hold_file) and time.time() < deadline:
        time.sleep(0.05)
    code = overwrite()
    start()
    sys.exit(code)
if name == "stop":
    stop()
    sys.exit(0)
if name == "is-active":
    print("active" if alive() else ("failed" if read_pid() is not None else "inactive"))
    sys.exit(0 if alive() else 3)
sys.exit(1)
"""


@dataclass
class FakeSystemctl:
    """systemctl の Mock を配置したフォルダと、受けた引数・起動したプロセス。"""

    bin_dir: Path
    record_dir: Path

    def calls(self) -> list[list[str]]:
        """受けた引数（`--user` を除く）。"""
        path = self.record_dir / "systemctl.jsonl"
        if not path.exists():
            return []
        return [cast("list[str]", json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines()]

    def pid(self) -> int | None:
        """最後に起動した常駐サーバーの PID。"""
        path = self.record_dir / "unit.pid"
        return int(path.read_text(encoding="utf-8")) if path.exists() else None

    def hold_restart(self) -> None:
        """次の `restart` を、プロセスを止めた後で待たせる。"""
        (self.record_dir / "hold-restart").touch()

    def release_restart(self) -> None:
        """待たせた `restart` に、起動へ進むよう合図する。"""
        (self.record_dir / "hold-restart").unlink(missing_ok=True)

    def overwrite_unit(self, text: str, *, times: int = 1, code: int = 0) -> None:
        """次の `start`・`restart` を times 回、ユニットを text に書き換えてから起動し、終了コード code で終わらせる。"""
        plan = {"text": text, "times": times, "code": code}
        (self.record_dir / "overwrite.json").write_text(json.dumps(plan), encoding="utf-8")

    def stop(self) -> None:
        """起動した常駐サーバーが動いていれば止める。"""
        pid = self.pid()
        if pid is not None and Path(f"/proc/{pid}").exists():
            os.kill(pid, signal.SIGTERM)


@pytest.fixture
def fake_systemctl(tmp_path: Path) -> Iterator[FakeSystemctl]:
    """systemctl の Mock を配置したフォルダを返却し、テストの後で起動した常駐サーバーを止める。"""
    bin_dir = tmp_path / "systemctl-bin"
    bin_dir.mkdir()
    record_dir = tmp_path / "systemctl-records"
    record_dir.mkdir()
    python = shutil.which("python3", path=SYSTEM_PATH) or sys.executable
    with unreachable_port() as project_index_port:
        _write_script(
            bin_dir / "systemctl",
            FAKE_SYSTEMCTL.format(
                python=python,
                record=str(record_dir),
                watchdog=str(WATCHDOG_SCRIPT),
                pytest_pid=os.getpid(),
                project_index_port=project_index_port,
            ),
        )
        fake = FakeSystemctl(bin_dir=bin_dir, record_dir=record_dir)
        yield fake
        fake.stop()
