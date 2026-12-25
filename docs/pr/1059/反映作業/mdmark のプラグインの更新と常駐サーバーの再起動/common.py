"""mdmark のプラグインの更新と常駐サーバーの再起動の各スクリプトが使用する対象と処理。"""

import json
import random
import re
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

# 含むことを確認するタグと、タグ・commit を参照する mdmark のクローン
TAG = "v0.17.2"
MDMARK_CLONE = Path("/home/shuhei2441/repo/mdmark")
# Claude Code のプラグインの記録（全アカウントの plugins はこのフォルダへのシンボリックリンク）
INSTALLED_PLUGINS = Path("/home/shuhei2441/.claude/plugins/installed_plugins.json")
PLUGIN = "mdmark@mdmark"
MARKETPLACE = "mdmark"
SCOPES = ("user", "project")
# project の範囲のプラグインをインストールしたフォルダ
PROJECT_DIR = Path("/home/shuhei2441")
SERVICE = "mdmark-mcp.service"
SERVICE_URL = "http://127.0.0.1:8782/mcp"
# 適用の前の値の記録（切り戻しが参照する）
RECORD = Path("/home/shuhei2441/.local/state/mdmark/reflection-pr1059.json")
# 切り戻しで、常駐サーバーの起動する commit を指定する一時の設定（端末の再起動で消える）
DROP_IN = Path("/run/user/1000/systemd/user/mdmark-mcp.service.d/reflection-pr1059.conf")
# 稼働中のサーバーが返却するバージョン（`v0.17.1+develop.8ba79ec` か、タグの配布物の `v0.17.2`）
VERSION = re.compile(r"(v\d+\.\d+\.\d+)(?:\+develop\.([0-9a-f]{7,40}))?")
# 一時的な通信エラーを表す出力
TRANSIENT = re.compile(r"timed? ?out|connection|could not resolve|unable to access|early eof|network|HTTP 5\d\d|error: 5\d\d", re.I)

# スクリプトの全体の期限。コマンドの待ちの上限 300 秒から、判定と出力の余裕 10 秒を引いた。内側の待ちは、この残りを超えない
SCRIPT_DEADLINE = time.monotonic() + 290
# 通信を伴う操作の合計。停止を上限まで待たない限り、起動に 160 秒以上を残す
NETWORK_BUDGET_SECONDS = 80
# 通信を伴う操作の 1 回の上限と回数。git fetch の実測 1.9 秒の 10 倍に、プラグインのコピーの分を加えた
NETWORK_TIMEOUT_SECONDS = 35
NETWORK_ATTEMPTS = 3
RETRY_BASE_SECONDS = 1
# 停止の待ち。サービスの TimeoutStopUSec 90 秒に、確認の余裕を加えた。
# 起動の待ちは、全体の期限の残りにする（起動の実測は、npx のキャッシュに無い commit で最大 157 秒、ある場合は 6〜46 秒）
STOP_TIMEOUT_SECONDS = 95
READY_INTERVAL_SECONDS = 1
# 端末の中で完結するコマンドと、稼働中のサーバーへの要求の上限
COMMAND_TIMEOUT_SECONDS = 20
REQUEST_TIMEOUT_SECONDS = 5
# 稼働中のサーバーが応答しない場合に、再取得を続ける上限（1 回の要求の上限の 6 回分）
RESPONSE_TIMEOUT_SECONDS = 30


class TransientError(RuntimeError):
    """再試行で解消する可能性がある通信の失敗。"""


def run(*command: str, cwd: Path | None = None, timeout: float = COMMAND_TIMEOUT_SECONDS) -> str:
    """コマンドの標準出力を返却する。失敗はコマンドと stderr を持つ RuntimeError、時間切れと通信の失敗は TransientError にする。"""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False, cwd=cwd)
    except subprocess.TimeoutExpired as error:
        raise TransientError(f"{' '.join(command)}\n{error}") from error
    if done.returncode != 0:
        detail = f"{done.stdout.strip()}\n{done.stderr.strip()}".strip()
        raise (TransientError if TRANSIENT.search(detail) else RuntimeError)(f"{' '.join(command)}\n{detail}")
    return done.stdout.strip()


def run_network(*command: str, deadline: float, cwd: Path | None = None, applied: Callable[[], bool] = lambda: False) -> None:
    """通信を伴うコマンドを、期限までの範囲で再試行する。再試行の前に `applied` が真なら、適用済みとして終える。"""
    for attempt in range(1, NETWORK_ATTEMPTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"{' '.join(command)}\n通信を伴う操作の合計が {NETWORK_BUDGET_SECONDS} 秒を超えました")
        try:
            run(*command, cwd=cwd, timeout=min(NETWORK_TIMEOUT_SECONDS, remaining))
            return
        except TransientError:
            if applied():
                return
            if attempt == NETWORK_ATTEMPTS:
                raise
            pause = RETRY_BASE_SECONDS * 2 ** (attempt - 1) * random.uniform(1, 1.5)
            time.sleep(min(pause, max(0.0, deadline - time.monotonic())))


def contains_tag(revision: str) -> bool:
    """revision（commit かタグ）が TAG の commit を含むかを返却する。クローンに無い commit は、取得してから判定する。"""
    git = ("git", "-C", str(MDMARK_CLONE))
    known = subprocess.run((*git, "cat-file", "-e", f"{revision}^{{commit}}"), capture_output=True, timeout=COMMAND_TIMEOUT_SECONDS, check=False)
    if known.returncode != 0:
        run_network(*git, "fetch", "--quiet", "--tags", "origin", deadline=min(time.monotonic() + NETWORK_BUDGET_SECONDS, SCRIPT_DEADLINE))
    command = (*git, "merge-base", "--is-ancestor", TAG, revision)
    done = subprocess.run(command, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_SECONDS, check=False)
    if done.returncode not in (0, 1):
        raise RuntimeError(f"{' '.join(command)}\n{done.stderr.strip()}")
    return done.returncode == 0


def plugin_entry(scope: str) -> dict[str, Any]:
    """指定した範囲にインストールした mdmark のプラグインの記録を返却する。"""
    plugins: dict[str, Any] = json.loads(INSTALLED_PLUGINS.read_text(encoding="utf-8"))["plugins"]
    for entry in plugins.get(PLUGIN, []):
        if entry.get("scope") == scope:
            return dict(entry)
    raise RuntimeError(f"{INSTALLED_PLUGINS} に、{scope} の範囲の {PLUGIN} がありません")


def server_version() -> str | None:
    """稼働中の常駐サーバーが MCP の `initialize` で返却するバージョンを返却する。待ち受けていなければ None。"""
    params = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "reflection-pr1059", "version": "1"}}
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params}).encode()
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    try:
        with urllib.request.urlopen(urllib.request.Request(SERVICE_URL, data=body, headers=headers), timeout=REQUEST_TIMEOUT_SECONDS) as response:
            text = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"{SERVICE_URL} が {error.code} を返却しました") from error
    except OSError:
        return None
    data = next((line.removeprefix("data:") for line in text.splitlines() if line.startswith("data:")), text)
    return str(json.loads(data)["result"]["serverInfo"]["version"])


def revision_of(version: str) -> str:
    """サーバーのバージョンから、ビルドの元の commit かタグを返却する。"""
    matched = VERSION.fullmatch(version)
    if matched is None:
        raise RuntimeError(f"バージョンの書式が異なります: {version}")
    return matched[2] or matched[1]


def package_commit(version: str) -> str:
    """そのバージョンの配布物を初めて入れた mdmark の commit（npx に指定できる）を返却する。"""
    git = ("git", "-C", str(MDMARK_CLONE))
    if "+" not in version:
        return run(*git, "rev-parse", f"{version}^{{commit}}")
    found = run(*git, "log", "origin/develop", "--format=%H", f"-S{version}", "--", "dist/index.js").split()
    if not found:
        raise RuntimeError(f"{version} の配布物を持つ commit が、{MDMARK_CLONE} の origin/develop にありません")
    return found[-1]


def main_pid() -> str:
    """サービスの主プロセスの PID を返却する（停止中は `0`）。"""
    return run("systemctl", "--user", "show", SERVICE, "-p", "MainPID", "--value")


def wait_until(condition: Callable[[], bool], *, deadline: float) -> bool:
    """条件が成り立つまで期限まで待ち、成り立ったかを返却する。"""
    while not condition():
        if time.monotonic() >= deadline:
            return False
        time.sleep(READY_INTERVAL_SECONDS)
    return True


def running_version() -> str | None:
    """稼働中の常駐サーバーのバージョンを返却する。主プロセスがあれば上限まで再取得し、停止中か上限まで応答が無ければ None。"""
    deadline = time.monotonic() + RESPONSE_TIMEOUT_SECONDS
    while True:
        version = server_version()
        if version is not None or main_pid() == "0" or time.monotonic() >= deadline:
            return version
        time.sleep(READY_INTERVAL_SECONDS)


def restart_server() -> str:
    """常駐サーバーを停止し（停止中は省く）、起動した後に応答したバージョンを返却する。"""
    run("systemctl", "--user", "daemon-reload")
    if main_pid() != "0":
        run("systemctl", "--user", "stop", "--no-block", SERVICE)
    # 以前のプロセスは、停止の途中も応答する。応答が無くなってから起動し、応答したものを起動した後のプロセスとする
    stop_deadline = min(time.monotonic() + STOP_TIMEOUT_SECONDS, SCRIPT_DEADLINE)
    if not wait_until(lambda: main_pid() == "0" and server_version() is None, deadline=stop_deadline):
        raise RuntimeError(f"{SERVICE} が {STOP_TIMEOUT_SECONDS} 秒以内に停止しません")
    if run("systemctl", "--user", "show", SERVICE, "-p", "ActiveState", "--value") == "failed":
        run("systemctl", "--user", "reset-failed", SERVICE)
    run("systemctl", "--user", "start", SERVICE)
    started = time.monotonic()
    if not wait_until(lambda: server_version() is not None, deadline=SCRIPT_DEADLINE):
        state = run("systemctl", "--user", "show", SERVICE, "-p", "ActiveState,SubState,Result,MainPID")
        raise RuntimeError(f"{SERVICE_URL} が、起動から {time.monotonic() - started:.0f} 秒以内に応答しません\n{state}")
    version = server_version()
    if version is None:
        raise RuntimeError(f"{SERVICE_URL} が、応答した後に停止しました")
    return version
