"""常駐サーバーの再起動の疎通確認: 常駐サーバーの状態・インストールしたプラグイン・ユニット・配信中のワークスペースの設定を読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1006/反映作業/常駐サーバーの再起動/疎通確認.py
"""

from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """対象ごとに読み取れるかを確認し、1 つでも失敗したら 1 を返却する。"""
    common.enter_venv()
    code = 0
    # 待ち受けていない（前の実行が起動の途中で失敗した）ときは、実行が起動する
    status = common.read_status()
    listening = status is not None
    print(f"常駐サーバーの状態: ok（{'待ち受けている' if listening else '待ち受けていない'}）")
    if status is not None:
        workspaces = common.served_workspaces(status)
        kept = [common.snapshot(workspace) for workspace in workspaces]
        print(f"配信中のワークスペースの設定: ok（{len(workspaces)} 件のうち、文字起こし後の挙動を持つものは {sum(one['action'] is not None or bool(one['edits']) for one in kept)} 件）")
    installed = common.installed_root()
    if installed is None:
        return common.fail("インストールしたプラグイン", f"{common.PLUGIN_ID} のフォルダが見つかりません")
    print(f"インストールしたプラグイン: ok（{installed.name}）")
    # 修正を取り込んだプラグインが無ければ、ユニットを読み込む関数も無い
    if not common.is_fixed(installed):
        return common.fail("修正を取り込んだプラグイン", f"{installed.name} に {common.FIXED_FILE} がありません。プラグインを更新してから実行してください")
    common.use_plugin(installed)
    import ensure_server

    if ensure_server.read_unit(os.environ) is None:
        code = common.fail("ユニットの設定", f"{ensure_server.unit_path(os.environ)} がありません")
    else:
        print("ユニットの設定: ok")
    return code


if __name__ == "__main__":
    sys.exit(main())
