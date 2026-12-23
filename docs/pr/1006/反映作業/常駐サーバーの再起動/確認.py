"""常駐サーバーの再起動の確認: 修正を取り込んだコードで動き、ユニットの環境変数が再起動の前と一致し、配信中のワークスペースが文字起こし後の挙動を持たないことを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1006/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

import common

# 応答するまで待つ上限の秒数（再起動のコマンドが待ち受けまで待つため、起動を待つ上限と同じ）
WAIT_SEC = 30.0

# 起動時の移し替えが終わるまで待つ上限の秒数（配信中の約 10 件の移し替えは数秒で終わる）
MIGRATE_WAIT_SEC = 60.0


def main() -> int:
    """動いているコードと環境変数を確認し、1 つでも違えば 1 を返却する。"""
    common.enter_venv()
    status = common.wait_status(WAIT_SEC)
    if status is None:
        return common.fail("待ち受け", f"GET {common.STATUS_URL}: {WAIT_SEC} 秒までに応答しません")
    print(f"待ち受け: ok（pid {status.get('pid')}）")
    running = Path(str(status.get("plugin_root")))
    if not common.is_fixed(running):
        return common.fail("動いているコード", f"plugin_root {running} が修正を含みません")
    print(f"動いているコード: ok（{running.name}）")
    common.use_plugin(running)
    import ensure_server

    started = common.unit_plugin_root(ensure_server.unit_path(os.environ))
    if started != running:
        return common.fail("ユニットが起動するプラグイン", f"{started}（動いているのは {running}）")
    print("ユニットが起動するプラグイン: ok")
    if not common.BACKUP_FILE.is_file():
        return common.fail("ユニットの環境変数", f"比べる記録 {common.BACKUP_FILE} がありません")
    before = json.loads(common.BACKUP_FILE.read_text(encoding="utf-8"))["env"]
    unit = ensure_server.read_unit(os.environ)
    after = {} if unit is None else common.env_hashes(unit.env)
    changed = common.changed_names(before, after)
    if changed:
        return common.fail("ユニットの環境変数", f"再起動の前と違います: {', '.join(changed)}")
    print(f"ユニットの環境変数: ok（{', '.join(after)}）")
    # 起動時の移し替えは待ち受けの後も続くため、終わるまで待つ
    deadline = time.monotonic() + MIGRATE_WAIT_SEC
    workspaces = [Path(name) for name in json.loads(common.BACKUP_FILE.read_text(encoding="utf-8"))["workspaces"]]
    while remaining := [one for one in workspaces if common.action_of(one) is not None or common.edits_with_action(one)]:
        if time.monotonic() >= deadline:
            return common.fail("ワークスペースの移し替え", f"文字起こし後の挙動が残っています: {', '.join(str(one) for one in remaining)}")
        time.sleep(common.RETRY_INTERVAL_SEC)
    print(f"ワークスペースの移し替え: ok（{len(workspaces)} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
