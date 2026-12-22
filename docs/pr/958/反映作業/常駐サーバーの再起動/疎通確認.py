"""常駐サーバーの再起動の疎通確認: 常駐サーバーの状態・インストールしたプラグイン・ユニット・ワークスペースの記録を読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/958/反映作業/常駐サーバーの再起動/疎通確認.py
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
    listening = common.read_status() is not None
    print(f"常駐サーバーの状態: ok（{'待ち受けている' if listening else '待ち受けていない'}）")
    installed = common.installed_root()
    if installed is None:
        return common.fail("インストールしたプラグイン", f"{common.PLUGIN_ID} のフォルダが見つかりません")
    print(f"インストールしたプラグイン: ok（{installed.name}）")
    # 修正を取り込んだプラグインが無ければ、ユニットを読み込む関数も無い
    if not (installed / common.FIXED_MARKER).is_file():
        return common.fail("修正を取り込んだプラグイン", f"{installed} に {common.FIXED_MARKER} がありません。プラグインを更新してから実行してください")
    common.use_plugin(installed)
    import ensure_server

    if ensure_server.read_unit(os.environ) is None:
        code = common.fail("ユニットの設定", f"{ensure_server.unit_path(os.environ)} がありません")
    else:
        print("ユニットの設定: ok")
    print(f"ワークスペースの記録: ok（threads.yaml {len(common.thread_files())} 件）")
    return code


if __name__ == "__main__":
    sys.exit(main())
