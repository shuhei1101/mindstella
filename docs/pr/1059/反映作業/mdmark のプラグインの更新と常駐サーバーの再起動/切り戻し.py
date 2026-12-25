"""実行スクリプトの記録から、常駐サーバーを前の commit で起動し、更新したプラグインの記録を前の値へ戻す。"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DROP_IN, INSTALLED_PLUGINS, PLUGIN, RECORD, restart_server, running_version  # noqa: E402


def restore_server(version: str, commit: str) -> None:
    """起動する commit を一時の設定で指定し、常駐サーバーを再起動する。停止中は起動のみになる。"""
    if running_version() == version:
        print("常駐サーバーの切り戻し: skipped")
        return
    DROP_IN.parent.mkdir(parents=True, exist_ok=True)
    DROP_IN.write_text(f"[Service]\nExecStart=\nExecStart=/bin/sh -c 'npx -y github:shuhei1101/mdmark#{commit} serve'\n", encoding="utf-8")
    started = restart_server()
    if started != version:
        raise RuntimeError(f"起動したバージョンが {started} で、記録の {version} と異なります")
    print(f"常駐サーバーの切り戻し: changed（{version}・{commit}）")


def restore_plugins(before: dict[str, dict[str, object]]) -> None:
    """更新した範囲の記録のみを、適用の前の値へ戻す。"""
    document = json.loads(INSTALLED_PLUGINS.read_text(encoding="utf-8"))
    changed = False
    for entry in document["plugins"].get(PLUGIN, []):
        old = before.get(entry.get("scope"))
        if old is None or entry["gitCommitSha"] == old["gitCommitSha"]:
            continue
        if not Path(str(old["installPath"])).is_dir():
            raise RuntimeError(f"前のプラグインのフォルダがありません: {old['installPath']}")
        entry.clear()
        entry.update(old)
        changed = True
    if not changed:
        print("プラグインの切り戻し: skipped")
        return
    shutil.copy2(INSTALLED_PLUGINS, INSTALLED_PLUGINS.with_name(f"{INSTALLED_PLUGINS.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}-pr1059"))
    temporary = INSTALLED_PLUGINS.with_name(f"{INSTALLED_PLUGINS.name}.pr1059.tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, INSTALLED_PLUGINS)
    print("プラグインの切り戻し: changed")


def main() -> int:
    """記録を参照し、プラグイン・常駐サーバーの順に戻す。"""
    if not RECORD.is_file():
        print(f"適用の前の値の記録: failed\n{RECORD} がありません")
        return 1
    try:
        before = json.loads(RECORD.read_text(encoding="utf-8"))
        print(f"適用の前の値の記録: ok（{RECORD}）")
        restore_plugins(before["plugins"])
        if before["server"] is None:
            print("常駐サーバーの切り戻し: skipped（適用の前のバージョンの記録が無い）")
        else:
            restore_server(before["server"]["version"], before["server"]["commit"])
    except (RuntimeError, OSError, KeyError, ValueError) as error:
        print(f"切り戻し: failed\n{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
