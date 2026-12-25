"""mdmark のプラグインの更新と常駐サーバーの再起動の各スクリプトが使用する対象と処理。"""

import json
import subprocess
import time
import urllib.error
import urllib.request
from http import HTTPStatus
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
# 起動コマンドの末尾。npx が取得した mdmark のパスを含むプロセスを選ぶ
SERVE_SUFFIX = "/node_modules/.bin/mdmark"
# 適用の前の値の記録（切り戻しが参照する）
RECORD = Path("/home/shuhei2441/.local/state/mdmark/reflection-pr1059.json")
# 切り戻しで、常駐サーバーの起動する commit を指定する一時の設定（端末の再起動で消える）
DROP_IN = Path("/run/user/1000/systemd/user/mdmark-mcp.service.d/reflection-pr1059.conf")
COMMAND_TIMEOUT_SECONDS = 60
# 再起動の後、npx が mdmark を取得して待ち受けるまで待つ上限と、確認の間隔（合計をスクリプトの待ちの上限 300 秒に収める）
READY_TIMEOUT_SECONDS = 120
READY_INTERVAL_SECONDS = 2
REQUEST_TIMEOUT_SECONDS = 5


def run(*command: str, cwd: Path | None = None) -> str:
    """コマンドの標準出力を返却する。失敗と時間切れは、コマンドと stderr を持つ RuntimeError にする。"""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_SECONDS, check=False, cwd=cwd)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{' '.join(command)}\n{error}") from error
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command)}\n{done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def contains_tag(commit: str) -> bool:
    """commit が TAG の commit を含むかを返却する。クローンに無い commit は、取得してから判定する。"""
    known = subprocess.run(("git", "-C", str(MDMARK_CLONE), "cat-file", "-e", f"{commit}^{{commit}}"), capture_output=True, timeout=COMMAND_TIMEOUT_SECONDS, check=False)
    if known.returncode != 0:
        run("git", "-C", str(MDMARK_CLONE), "fetch", "--quiet", "origin")
    command = ("git", "-C", str(MDMARK_CLONE), "merge-base", "--is-ancestor", TAG, commit)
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


def server_commit() -> str:
    """稼働中の常駐サーバーが読み込んだ mdmark の commit を返却する。"""
    group = run("systemctl", "--user", "show", SERVICE, "-p", "ControlGroup", "--value")
    if not group:
        raise RuntimeError(f"{SERVICE} が動いていません")
    for pid in Path(f"/sys/fs/cgroup{group}/cgroup.procs").read_text(encoding="utf-8").split():
        arguments = Path(f"/proc/{pid}/cmdline").read_text(encoding="utf-8").split("\0")
        script = next((argument for argument in arguments if argument.endswith(SERVE_SUFFIX)), None)
        if script is None:
            continue
        lock = Path(script).parent.parent / ".package-lock.json"
        # 起動した後に取得し直していると、記録の commit は稼働中のコードと一致しない
        if lock.stat().st_mtime > Path(f"/proc/{pid}").stat().st_mtime:
            raise RuntimeError(f"{lock} が、プロセス {pid} の起動より後に書き換えられています")
        packages: dict[str, Any] = json.loads(lock.read_text(encoding="utf-8"))["packages"]
        return str(packages["node_modules/mdmark"]["resolved"]).rpartition("#")[2]
    raise RuntimeError(f"{SERVICE} に、mdmark を実行しているプロセスがありません")


def listening() -> bool:
    """常駐サーバーが HTTP の要求に応答するかを返却する（MCP のエンドポイントは GET に 405 を返却する）。"""
    try:
        with urllib.request.urlopen(SERVICE_URL, timeout=REQUEST_TIMEOUT_SECONDS):
            return True
    except urllib.error.HTTPError as error:
        return error.code < HTTPStatus.INTERNAL_SERVER_ERROR
    except OSError:
        return False


def restart_server() -> str:
    """常駐サーバーを再起動し、待ち受けを確認してから、読み込んだ commit を返却する。"""
    run("systemctl", "--user", "daemon-reload")
    run("systemctl", "--user", "restart", SERVICE)
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    last = "応答がありません"
    while time.monotonic() < deadline:
        if listening():
            try:
                return server_commit()
            except (RuntimeError, OSError, KeyError) as error:
                last = str(error)
        time.sleep(READY_INTERVAL_SECONDS)
    raise RuntimeError(f"{SERVICE_URL} が {READY_TIMEOUT_SECONDS} 秒以内に使用できる状態になりません: {last}")
