"""常駐サーバーの再起動: 修正の前のコードで動いている常駐サーバーを、インストールしたプラグインで再起動する。今のユニットの環境変数を維持する。

待ち受けていない（前の実行が起動の途中で失敗した）ときは、停止を省いて起動する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/958/反映作業/常駐サーバーの再起動/実行.py [--dry-run]
"""

from __future__ import annotations

import inspect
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
    # 前の状態の記録（切り戻しで起動するプラグインと、確認で比べる環境変数）
    if status is not None:
        # 待ち受けている: 動いているプラグインと今のユニットから作る
        previous: Path | None = Path(str(status.get("plugin_root")))
        record = None
    elif common.BACKUP_FILE.is_file():
        # 前の実行の途中で止まった: 前の実行が残した記録を維持する
        record = json.loads(common.BACKUP_FILE.read_text(encoding="utf-8"))
        previous = Path(record["plugin_root"])
    else:
        # 記録も無い: ユニットが起動するプラグインを使用する
        previous = common.unit_plugin_root(ensure_server.unit_path(os.environ))
        record = None
    if previous is None:
        return common.fail("前提確認", "前のプラグインのフォルダを、常駐サーバーの状態・前の実行の記録・ユニットのどれからも取得できません")
    if missing := ensure_server.missing_plugin_files(previous):
        return common.fail("前提確認", f"前のプラグイン {previous} に {', '.join(missing)} が無く、切り戻しで起動できません")
    print("前提確認: ok")

    # 計画（--dry-run もここを通る）
    print(f"{'動いている' if status is not None else '待ち受けていない。前の'}コード: {previous.name} / インストールしたコード: {installed.name}")
    print(f"維持する環境変数: {', '.join(sorted(unit.env))}")
    try:
        inspect.signature(ensure_server.restart_environ).bind(unit, os.environ)
    except TypeError as error:
        return common.fail("restart_environ の引数", str(error))
    print("restart_environ の引数: ok")
    environ = ensure_server.restart_environ(unit, os.environ)
    # 修正を取り込んだコードで待ち受けている: 何もしない
    if status is not None and (previous / common.FIXED_MARKER).is_file():
        print("常駐サーバーの再起動: skipped")
        return 0
    command = [str(installed / "bin" / "mindstella"), "server", "restart"]
    if sys.argv[1:] == ["--dry-run"]:
        print(f"実行するコマンド: {' '.join(command)}")
        print("常駐サーバーの再起動: changed")
        return 0

    # 適用（前の状態の記録 → 再起動）
    if record is not None:
        print(f"前の状態の記録: skipped（前の実行の記録を維持する。{common.BACKUP_FILE}）")
    else:
        common.BACKUP_FILE.parent.mkdir(parents=True, exist_ok=True)
        record = {"plugin_root": str(previous), "installed": str(installed), "env": common.env_hashes(unit.env)}
        common.BACKUP_FILE.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        print(f"前の状態の記録: changed（{common.BACKUP_FILE}）")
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
