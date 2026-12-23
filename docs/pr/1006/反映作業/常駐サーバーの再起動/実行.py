"""常駐サーバーの再起動: 修正の前のコードで動いている常駐サーバーを、インストールしたプラグインで再起動する。今のユニットの環境変数を維持する。

再起動した常駐サーバーは、配信中のワークスペースの設定と保存待ちの編集から文字起こし後の挙動を削除する。切り戻しで書き戻せるように、再起動の前の値を控える。
待ち受けていない（前の実行が起動の途中で失敗した）ときは、停止を省いて起動する。控えるワークスペースを常駐サーバーの状態から取得するため、前の実行の記録が無ければ失敗にする。
修正を取り込んだコードで動いていても、ユニットが別のプラグインを指していれば、書き直すために再起動する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/1006/反映作業/常駐サーバーの再起動/実行.py [--dry-run]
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
    if not common.is_fixed(installed):
        return common.fail(
            "前提確認",
            f"インストールしたプラグイン {installed.name} が修正を含みません（{common.FIXED_FILE} が無い）。プラグインを更新してから実行してください",
        )
    common.use_plugin(installed)
    import ensure_server

    unit = ensure_server.read_unit(os.environ)
    if unit is None:
        return common.fail("前提確認", f"{ensure_server.unit_path(os.environ)} がありません")
    # 前の状態の記録（切り戻しで起動するプラグインと、確認で比べる環境変数）
    if status is not None:
        # 待ち受けている: 動いているプラグインと今のユニットから作る
        previous = Path(str(status.get("plugin_root")))
        record = None
    elif common.BACKUP_FILE.is_file():
        # 前の実行の途中で止まった: 前の実行が残した記録を維持する
        record = json.loads(common.BACKUP_FILE.read_text(encoding="utf-8"))
        previous = Path(record["plugin_root"])
    else:
        # 記録も無い: 控えるワークスペースを取得できない
        return common.fail("前提確認", "常駐サーバーが待ち受けておらず、前の実行の記録もないため、控えるワークスペースを取得できません。mindstella server restart で前のプラグインを起動してから実行してください")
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
    if status is not None and common.is_fixed(previous):
        started = common.unit_plugin_root(ensure_server.unit_path(os.environ))
        # 修正を取り込んだコードで待ち受け、ユニットも同じプラグインを指している: 何もしない
        if started == previous:
            print("常駐サーバーの再起動: skipped")
            return 0
        # 再起動の後にユニットだけが書き換えられた: 前の実行の記録と環境変数が同じ場合だけ、書き直せる
        print(f"ユニットが起動するプラグイン: {started}（動いているのは {previous}）")
        if not common.BACKUP_FILE.is_file():
            return common.fail("ユニットの環境変数", f"書き換えられる前と比べる記録 {common.BACKUP_FILE} がありません")
        record = json.loads(common.BACKUP_FILE.read_text(encoding="utf-8"))
        if changed := common.changed_names(record["env"], common.env_hashes(unit.env)):
            return common.fail(
                "ユニットの環境変数",
                f"再起動の前と違うため、今のユニットの値では再起動できません: {', '.join(changed)}。正しい値を持つシェルで mindstella server restart を実行してください",
            )
        print("ユニットの環境変数: ok")
    # 待ち受けていれば、動いている常駐サーバーが配信中のワークスペースの値を控える
    workspaces = {} if status is None else {str(one): common.snapshot(one) for one in common.served_workspaces(status)}
    targets = [name for name, kept in workspaces.items() if kept["action"] is not None or kept["edits"]]
    print(f"控えるワークスペース: {len(workspaces)} 件（文字起こし後の挙動を持つものは {len(targets)} 件）")
    for name in targets:
        print(f"  {name}: 設定 {workspaces[name]['action']} / 保存待ちの編集 {len(workspaces[name]['edits'])} 件")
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
        record = {"plugin_root": str(previous), "installed": str(installed), "env": common.env_hashes(unit.env), "workspaces": workspaces}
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
