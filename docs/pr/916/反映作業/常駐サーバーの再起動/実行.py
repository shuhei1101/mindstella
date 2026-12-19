"""常駐サーバーの再起動: 修正の前のコードで動いている常駐サーバーを、インストールしたプラグインで起動し直す。

起動し直した常駐サーバーは、ID の一覧のワークスペースごとに互いを待たずに残りの移し替えの手順を適用し、改名前の配信の設定を指す端末の設定の行を付け替えて配り始める。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/916/反映作業/常駐サーバーの再起動/実行.py [--dry-run]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーの状態の URL
STATUS_URL = "http://127.0.0.1:8784/_admin/status"

# 状態の取得を打ち切る秒数
STATUS_TIMEOUT_SEC = 5.0

# インストールしたプラグインの ID
PLUGIN_ID = "mindstella@mindstella"

# 修正を取り込んだコードだけが持つファイル（プラグインのフォルダからの相対パス）
FIXED_MARKER = "skills/mindmap/migrations/v0.14.0/scripts/reset_unsupported_mdmark_version.py"

# 起動し直す前に動いていたプラグインのフォルダを退避するファイル（切り戻しが参照する。Git 管理外の状態のフォルダ）
BACKUP_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mindstella" / "reflection" / "pr916-常駐サーバーの再起動.json"

# 起動し直すコマンドを打ち切る秒数（起動の確認の上限 10 秒と systemd の停止・起動を含む）
RESTART_TIMEOUT_SEC = 120


def _fail(step: str, detail: str) -> int:
    """失敗した手順と理由を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1


def _installed_root() -> Path | None:
    """インストールしたプラグインのフォルダを返却する。無ければ None。"""
    listed = subprocess.run(
        ["claude", "plugin", "list", "--json"], capture_output=True, text=True, check=False
    )
    if listed.returncode != 0:
        return None
    for plugin in json.loads(listed.stdout):
        if plugin.get("id") == PLUGIN_ID:
            return Path(str(plugin.get("installPath")))
    return None


def main() -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    # 前提確認
    dry_run = sys.argv[1:] == ["--dry-run"]
    if sys.argv[1:] not in ([], ["--dry-run"]):
        return _fail("前提確認", f"受け付けない引数です: {sys.argv[1:]}")
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=STATUS_TIMEOUT_SEC) as response:
            status = json.loads(response.read().decode("utf-8"))
    except Exception as error:  # noqa: BLE001
        return _fail("前提確認", f"GET {STATUS_URL}: {error}")
    installed = _installed_root()
    if installed is None or not installed.is_dir():
        return _fail("前提確認", f"{PLUGIN_ID} のインストールしたフォルダが見つかりません")
    if not (installed / FIXED_MARKER).is_file():
        return _fail(
            "前提確認",
            f"インストールしたプラグイン {installed.name} が修正を含みません（{FIXED_MARKER} が無い）。"
            "プラグインを取り直してから実行してください",
        )
    print("前提確認: ok")
    running = Path(str(status.get("plugin_root") or ""))
    print(f"動いているコード: {running.name} / インストールしたコード: {installed.name}")
    # 計画（--dry-run もここを通る）: 動いているコードが修正を含めば何もしない
    if (running / FIXED_MARKER).is_file():
        print("常駐サーバーの再起動: skipped")
        return 0
    if dry_run:
        print(f"実行するコマンド: {installed / 'bin' / 'mindstella'} server restart")
        print("常駐サーバーの再起動: changed")
        return 0
    # 適用（退避 → 起動し直し）
    if not (running / "bin" / "mindstella").is_file():
        return _fail("退避", f"動いているプラグインのフォルダ {running} に bin/mindstella が無く、切り戻しで起動できません")
    BACKUP_FILE.parent.mkdir(parents=True, exist_ok=True)
    BACKUP_FILE.write_text(json.dumps({"plugin_root": str(running)}, ensure_ascii=False), encoding="utf-8")
    print(f"退避: changed（{BACKUP_FILE}）")
    command = [str(installed / "bin" / "mindstella"), "server", "restart"]
    restarted = subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=RESTART_TIMEOUT_SEC
    )
    print(restarted.stdout, end="")
    if restarted.returncode != 0:
        return _fail("常駐サーバーの再起動", f"{' '.join(command)}: {restarted.returncode}\n{restarted.stderr}")
    print("常駐サーバーの再起動: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
