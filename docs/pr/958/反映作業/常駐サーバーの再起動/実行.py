"""常駐サーバーの再起動: 修正の前のコードで動いている常駐サーバーを、インストールしたプラグインで再起動する。今のユニットの環境変数を維持する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/958/反映作業/常駐サーバーの再起動/実行.py [--dry-run]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import common


def main() -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    common.enter_venv()
    # 前提確認
    if sys.argv[1:] not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {sys.argv[1:]}")
    status = common.read_status()
    if status is None:
        return common.fail("前提確認", f"GET {common.STATUS_URL} を取得できません")
    installed = common.installed_root()
    if installed is None:
        return common.fail("前提確認", f"{common.PLUGIN_ID} のフォルダが見つかりません")
    if not (installed / common.FIXED_MARKER).is_file():
        return common.fail(
            "前提確認",
            f"インストールしたプラグイン {installed.name} が修正を含みません（{common.FIXED_MARKER} が無い）。プラグインを更新してから実行してください",
        )
    common.use_plugin(installed)
    import ensure_server

    unit = ensure_server.read_unit(os.environ)
    if unit is None:
        return common.fail("前提確認", f"{ensure_server.unit_path(os.environ)} がありません")
    running = Path(str(status.get("plugin_root")))
    if missing := ensure_server.missing_plugin_files(running):
        return common.fail("前提確認", f"動いているプラグイン {running} に {', '.join(missing)} が無く、切り戻しで起動できません")
    print("前提確認: ok")

    # 計画（--dry-run もここを通る）
    print(f"動いているコード: {running.name} / インストールしたコード: {installed.name}")
    print(f"維持する環境変数: {', '.join(sorted(unit.env))}")
    if (running / common.FIXED_MARKER).is_file():
        print("常駐サーバーの再起動: skipped")
        return 0
    command = [str(installed / "bin" / "mindstella"), "server", "restart"]
    if sys.argv[1:] == ["--dry-run"]:
        print(f"実行するコマンド: {' '.join(command)}")
        print("常駐サーバーの再起動: changed")
        return 0

    # 適用（前の状態の記録 → 再起動）
    common.BACKUP_FILE.parent.mkdir(parents=True, exist_ok=True)
    record = {"plugin_root": str(running), "installed": str(installed), "env": common.env_hashes(unit.env)}
    common.BACKUP_FILE.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    print(f"前の状態の記録: changed（{common.BACKUP_FILE}）")
    environ = ensure_server.restart_environ(unit, os.environ)
    try:
        restarted = subprocess.run(command, capture_output=True, text=True, check=False, timeout=common.RESTART_TIMEOUT_SEC, env=environ)
    except subprocess.TimeoutExpired as error:
        return common.fail("常駐サーバーの再起動", str(error))
    print(restarted.stdout, end="")
    if restarted.returncode != 0:
        return common.fail("常駐サーバーの再起動", f"{' '.join(command)}: {restarted.returncode}\n{restarted.stderr}")
    print("常駐サーバーの再起動: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
