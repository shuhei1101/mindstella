"""mdmark のプラグインと常駐サーバーが、v0.17.1 以降のコードで動いているかを確認する。対象の状態は変えない。"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

# 比べる元のタグと、タグ・commit を参照する mdmark のクローン
TAG = "v0.17.1"
MDMARK_CLONE = Path("/home/shuhei2441/repo/mdmark")
# Claude Code のプラグインの記録（全アカウントの plugins はこのフォルダへのシンボリックリンク）
INSTALLED_PLUGINS = Path("/home/shuhei2441/.claude/plugins/installed_plugins.json")
PLUGIN = "mdmark@mdmark"
# 確認するインストールの範囲
SCOPES = ("user", "project")
SERVICE = "mdmark-mcp.service"
# 起動コマンドの末尾。npx が取得した mdmark のパスを含むプロセスを選ぶ
SERVE_SUFFIX = "/node_modules/.bin/mdmark"
COMMAND_TIMEOUT_SECONDS = 20


def run(*command: str) -> str:
    """コマンドの標準出力を返却する。失敗は、コマンドと stderr を持つ RuntimeError にする。"""
    done = subprocess.run(command, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_SECONDS, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command)}\n{done.stderr.strip()}")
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


def plugin_commit(scope: str) -> str:
    """指定した範囲にインストールした mdmark のプラグインの commit を返却する。"""
    plugins: dict[str, Any] = json.loads(INSTALLED_PLUGINS.read_text(encoding="utf-8"))["plugins"]
    for entry in plugins.get(PLUGIN, []):
        if entry.get("scope") == scope:
            return str(entry["gitCommitSha"])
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


def main() -> int:
    """対象ごとに commit を取り、TAG の commit を含むかを出力する。"""
    targets = [(f"プラグイン {PLUGIN}（{scope}）", lambda scope=scope: plugin_commit(scope)) for scope in SCOPES]
    targets.append((f"常駐サーバー {SERVICE}", server_commit))
    failed = False
    for label, read_commit in targets:
        try:
            commit = read_commit()
            result = "ok" if contains_tag(commit) else "failed"
            detail = f"{commit} は {TAG} を{'含む' if result == 'ok' else '含まない'}"
        except (RuntimeError, OSError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
            result, detail = "failed", str(error)
        print(f"{label}: {result}")
        print(detail)
        failed = failed or result == "failed"
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
