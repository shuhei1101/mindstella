"""常駐サーバーの再起動: 修正の前のコードで動いている常駐サーバーを、インストールしたプラグインで起動し直す。

稼働中のユニットの環境変数を引き継ぎ、起動スクリプトの登録の環境変数（確認用のフックを含む）を加えて起動し直す。
「ゲートウェイのフックへの確認の追加」の後に実行する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/937/反映作業/常駐サーバーの再起動/実行.py [--dry-run]
"""

from __future__ import annotations

import json
import os
import shlex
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
FIXED_MARKER = "skills/mindmap/scripts/preview_hooks.py"

# 起動し直す前に動いていたプラグインのフォルダを退避するファイル（切り戻しが参照する。Git 管理外の状態のフォルダ）
BACKUP_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mindstella" / "reflection" / "pr937-常駐サーバーの再起動.json"

# 常駐サーバーのユニット
UNIT_NAME = "mindstella.service"

# 起動スクリプトの登録
REGISTRATION_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mindstella" / "registration.json"

# ユニットから引き継ぐ、MINDSTELLA_ で始まらない環境変数（起動スクリプトがユニットに書き込むもの）
KEPT_NAMES = ("PATH", "TMUX_TMPDIR", "PROJECT_INDEX_PORT", "XDG_STATE_HOME")

# 確認用のフックの環境変数
CHECK_ENV = "MINDSTELLA_PREVIEW_CHECK_HOOK"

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


def _unit_env() -> dict[str, str]:
    """稼働中のユニットの環境変数を返却する。"""
    shown = subprocess.run(
        ["systemctl", "--user", "show", UNIT_NAME, "--property=Environment", "--value"],
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(word.split("=", 1) for word in shlex.split(shown.stdout))


def _restart_env(*, with_registration: bool) -> dict[str, str]:
    """起動し直すコマンドの環境変数を返却する。

    ユニットは実行したシェルの環境変数で書き直されるため、シェルの MINDSTELLA_ の値を除き、稼働中のユニットの値と起動スクリプトの登録の値を指定する。
    """
    env = {name: value for name, value in os.environ.items() if not name.startswith("MINDSTELLA_")}
    env |= {
        name: value
        for name, value in _unit_env().items()
        if name.startswith("MINDSTELLA_") or name in KEPT_NAMES
    }
    if with_registration:
        env |= json.loads(REGISTRATION_FILE.read_text(encoding="utf-8"))["env"]
    return env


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
    # 計画（--dry-run もここを通る）: 動いているコードが修正を含み、確認用のフックがユニットにあれば何もしない
    env = _restart_env(with_registration=True)
    if CHECK_ENV not in env:
        return _fail("前提確認", f"起動スクリプトの登録に {CHECK_ENV} がありません。「ゲートウェイのフックへの確認の追加」を先に実行してください")
    current = _unit_env()
    print("ユニットの環境変数:")
    for name in sorted(name for name in env if name.startswith("MINDSTELLA_")):
        print(f"  {name}: {'変えない' if current.get(name) == env[name] else '追加・変更する'}")
    if (running / FIXED_MARKER).is_file() and current.get(CHECK_ENV) == env[CHECK_ENV]:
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
    # 修正を含むコードから起動し直すとき（確認用のフックの追加だけ）は、前の実行の退避を残す
    if not (running / FIXED_MARKER).is_file():
        BACKUP_FILE.write_text(json.dumps({"plugin_root": str(running)}, ensure_ascii=False), encoding="utf-8")
        print(f"退避: changed（{BACKUP_FILE}）")
    else:
        print("退避: skipped")
    command = [str(installed / "bin" / "mindstella"), "server", "restart"]
    restarted = subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=RESTART_TIMEOUT_SEC, env=env
    )
    print(restarted.stdout, end="")
    if restarted.returncode != 0:
        return _fail("常駐サーバーの再起動", f"{' '.join(command)}: {restarted.returncode}\n{restarted.stderr}")
    print("常駐サーバーの再起動: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
