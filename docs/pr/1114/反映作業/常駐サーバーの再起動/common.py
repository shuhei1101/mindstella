"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
作業に固有の処理は、切り戻しの前に行う、常駐サーバーの停止と `input-watch.json` の削除のみ。
この処理を `ReflectionWork` の `restore` に記載しないのは、`restore` が前のバージョンの起動の後に実行され、対象も再起動の前に配信していたワークスペースのみのため、起動の前に全てのワークスペースの `input-watch.json` を削除できないため。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない場合がある）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts"))

import ensure_server
import reflection_restart
import state

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"

# 作業 PR の番号と作業名（前の状態の記録のファイル名になる）
PR_NUMBER = 1114
WORK_NAME = "常駐サーバーの再起動"


def enter_venv() -> None:
    """スキル専用の仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す。無ければ終了コード 1。"""
    if Path(sys.prefix) == VENV_PYTHON.parent.parent:
        return
    if not VENV_PYTHON.is_file():
        print("前提確認: failed")
        sys.exit(f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}")
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(pr_number=PR_NUMBER, name=WORK_NAME, folder=Path(__file__).resolve().parent, snapshot=None, restore=None, verify=None)


def prepare_rollback(work: reflection_restart.ReflectionWork) -> bool:
    """常駐サーバーを停止し、前のバージョンが読み込めない `input-watch.json` を削除する。失敗したら偽を返却する。"""
    record = state.state_root(os.environ) / "reflection" / f"pr{PR_NUMBER}-{WORK_NAME}.json"
    unit = ensure_server.read_unit(os.environ)
    # 切り戻し先が分からない: 何も変えずに、共通処理の前提確認で止める
    if not record.is_file() or unit is None:
        return True
    deadline = time.monotonic() + reflection_restart.TOTAL_TIMEOUT_SEC
    status = ensure_server.fetch_status(int(unit.env.get("MINDSTELLA_PORT") or reflection_restart.MINDSTELLA_DEFAULT_PORT))
    if isinstance(status, dict):
        running = Path(str(status.get("plugin_root")))
        # 前のバージョンで動いている: 前のバージョンが書き込んだ記録を残す
        if reflection_restart.needs_update(work, running, fetch=True, deadline=deadline):
            print("入力の状況の削除: skipped（前のバージョンで動いている）")
            return True
        done = reflection_restart.run_command([f"{running}/bin/mindstella", "server", "stop"], timeout=deadline - time.monotonic())
        if done.returncode != 0:
            print("常駐サーバーの停止: failed")
            print(f"{running}/bin/mindstella server stop: 終了コード {done.returncode}\n{done.stderr.strip()}", file=sys.stderr)
            return False
        print("常駐サーバーの停止: changed")
    deleted = delete_input_watches(state.state_root(unit.env))
    print(f"入力の状況の削除: {f'changed（{deleted} 件）' if deleted else 'skipped'}")
    return True


def delete_input_watches(root: Path) -> int:
    """状態のフォルダの全てのワークスペースの `input-watch.json` を削除し、件数を返却する。"""
    paths = sorted((root / "workspaces").glob("*/input-watch.json"))
    for path in paths:
        path.unlink()
    return len(paths)
